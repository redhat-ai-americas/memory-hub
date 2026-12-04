"""Admin privacy boundary (#667, PR 710 review) against a real PostgreSQL + pgvector database.

A personal (user-scope) memory must not reach an administrator through any
dashboard path: no content, and no metadata either (ID, owner, timestamps,
counts, graph nodes or edges, browse or export rows).

Uses the repository's integration database (tests/integration/compose.yaml,
localhost:15433) and skips when it is not reachable:

    podman compose -f tests/integration/compose.yaml up -d
    cd memoryhub-ui/backend && pytest tests/test_admin_privacy_pg.py
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import shutil
import subprocess
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from memoryhub_core.authorization.actor import ActorContext
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.contradiction import ContradictionReport
from memoryhub_core.models.curation import CuratorRule
from memoryhub_core.models.memory import MemoryNode, MemoryRelationship
from memoryhub_core.models.project import Project, ProjectMembership
from memoryhub_core.models.schemas import MemoryNodeCreate, MemoryNodeUpdate
from memoryhub_core.queries.mutations import RelationshipBoundaryError
from memoryhub_core.services.embeddings import MockEmbeddingService
from memoryhub_core.services.entity import create_mentions_relationship, find_or_create_entity
from memoryhub_core.services.exceptions import CurationBlockedError
from memoryhub_core.services.memory import create_memory, delete_memory, update_memory
from memoryhub_core.services.project import list_projects_for_tenant
from memoryhub_core.services.project_governance import create_project
from sqlalchemy import delete, event, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src import human_adapters
from src.authorization import Access, Principal, get_access
from src.config import Settings, get_settings
from src.database import get_db
from src.main import app

TENANT = "tenant-privacy"
REPO = Path(__file__).resolve().parents[3]


def _url() -> str:
    env = os.environ.get
    return (f"postgresql+asyncpg://{env('MEMORYHUB_DB_USER', 'memoryhub')}:"
            f"{env('MEMORYHUB_DB_PASSWORD', 'memoryhub-test')}@{env('MEMORYHUB_DB_HOST', 'localhost')}:"
            f"{env('MEMORYHUB_DB_PORT', '15433')}/{env('MEMORYHUB_DB_NAME', 'memoryhub')}")


@pytest.fixture(scope="module")
def database():
    engine = create_async_engine(_url(), poolclass=NullPool)

    async def reachable() -> bool:
        try:
            async with engine.connect() as conn:
                await conn.execute(text("select 1"))
            return True
        except Exception:  # noqa: BLE001
            return False

    if not asyncio.run(reachable()):
        # CI sets MEMORYHUB_REQUIRE_PG=1: there the privacy boundary must be proven, never skipped.
        if os.environ.get("MEMORYHUB_REQUIRE_PG") == "1":
            pytest.fail("MEMORYHUB_REQUIRE_PG=1 but PostgreSQL is not reachable")
        pytest.skip("Integration PostgreSQL (localhost:15433) is not running")
    env = {**os.environ, "MEMORYHUB_DB_PORT": os.environ.get("MEMORYHUB_DB_PORT", "15433"),
           "MEMORYHUB_DB_PASSWORD": os.environ.get("MEMORYHUB_DB_PASSWORD", "memoryhub-test")}
    alembic = shutil.which("alembic")
    assert alembic, "alembic executable is required for PostgreSQL integration tests"
    migrated = subprocess.run([alembic, "upgrade", "head"], cwd=REPO, env=env,
                              capture_output=True, text=True)
    assert migrated.returncode == 0, migrated.stderr
    yield engine


@pytest.fixture
async def env(database):
    """Project 'atlas': alice member, bob admin, carol member. alice owns agent alice-agent."""
    async with database.begin() as conn:
        # The audit table has forced append-only RLS; DELETE silently keeps rows.
        # This integration database is dedicated to tests, so reset it here.
        await conn.execute(text("truncate audit_log"))
        for table in ("contradiction_reports", "memory_relationships", "memory_nodes",
                      "curator_rules"):
            await conn.execute(text(f"delete from {table} where tenant_id = :t"), {"t": TENANT})
        await conn.execute(text("delete from project_memberships where project_id = 'atlas-p'"))
        await conn.execute(text("delete from projects where name = 'atlas-p'"))
    sessions = async_sessionmaker(database, expire_on_commit=False)
    async with sessions() as db:
        db.add(Project(name="atlas-p", tenant_id=TENANT, created_by="bob"))
        await db.flush()
        for user, role in (("alice", "member"), ("bob", "admin"), ("carol", "member")):
            db.add(ProjectMembership(project_id="atlas-p", user_id=user, role=role, joined_by="bob"))
        await db.commit()
    embedding = MockEmbeddingService()
    who = {"access": None}

    async def db_dep():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = db_dep
    app.dependency_overrides[get_access] = lambda: who["access"]
    app.dependency_overrides[get_settings] = lambda: Settings(ui_tenant_id=TENANT, embedding_url="mock", mcp_server_url="http://127.0.0.1:9/")
    app.dependency_overrides[human_adapters.get_embedding_service] = lambda: embedding
    # The optional dependency was named get_optional_embedding before #772 and
    # get_browse_embedding after that PR. Override the actual function referenced
    # by OptionalEmbeddingDep so tests work at every point in the stacked PRs.
    optional_embedding_dependency = getattr(human_adapters, "get_browse_embedding", None)
    if optional_embedding_dependency is None:
        optional_embedding_dependency = human_adapters.get_optional_embedding
    app.dependency_overrides[optional_embedding_dependency] = lambda: embedding

    def act_as(name: str, role: str = "user") -> None:
        grants = {
            "alice": {"human_projects": {"atlas-p"}, "agents": {"alice-agent"}},
            "dana": {},
            "bob": {"human_projects": {"atlas-p"}, "human_project_admins": {"atlas-p"}},
            "carol": {"human_projects": {"atlas-p"}},
            "admin": {"human_projects": {"atlas-p"}, "human_project_admins": {"atlas-p"},
                      "moderation_scopes": {"project", "organizational"}},
        }[name]
        who["access"] = Access(principal=Principal(name, role, TENANT), **grants)

    async def seed(content: str, *, scope: str = "project", owner: str = "alice", actor: str = "alice-agent",
                   weight: float = 0.5, parent: uuid.UUID | None = None, branch: str | None = None) -> MemoryNode:
        async with sessions() as db:
            created, _ = await create_memory(MemoryNodeCreate(
                content=content, scope=scope, owner_id=owner, actor_id=actor, weight=weight,
                scope_id="atlas-p" if scope == "project" else None, parent_id=parent, branch_type=branch,
            ), db, embedding, tenant_id=TENANT, skip_curation=True)
            return created

    async def new_version(memory_id: uuid.UUID, content: str):
        async with sessions() as db:
            return await update_memory(memory_id, MemoryNodeUpdate(content=content), db, embedding,
                                       actor_id="alice", driver_id="alice")

    async def audit(event_type: str, actor: str, memory_id=None, minutes_ago: float = 0, **metadata):
        async with sessions() as db:
            db.add(AuditLog(event_type=event_type, actor_id=actor, driver_id=actor, scope="project",
                            owner_id="alice", memory_id=memory_id, decision="allowed", tenant_id=TENANT,
                            event_metadata=metadata or None,
                            timestamp=datetime.now(UTC) - timedelta(minutes=minutes_ago)))
            await db.commit()

    async def fetch(memory_id) -> MemoryNode:
        async with sessions() as db:
            return (await db.execute(select(MemoryNode).where(MemoryNode.id == memory_id))).scalar_one()

    act_as("alice")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield {"http": http, "act_as": act_as, "seed": seed, "new_version": new_version, "audit": audit,
               "fetch": fetch, "sessions": sessions}
class _Clients:
    def json(self):
        return []


@pytest.mark.parametrize("actor", ["alice-agent", None])
async def test_writer_facet_and_filter_share_actual_author_with_legacy_fallback(env, actor):
    note = await env["seed"]("Written through a client", owner="alice", actor=actor)
    http = env["http"]
    writer = actor or "alice"
    browsed = await http.get("/api/memories/browse")
    assert browsed.status_code == 200, browsed.text
    assert browsed.json()["facets"]["writers"] == [{"value": writer, "count": 1}]
    for path, field in (("/api/memories/browse", "items"), ("/api/graph/all", "nodes")):
        filtered = await http.get(path, params={"actor": writer})
        assert filtered.status_code == 200, filtered.text
        assert {row["id"] for row in filtered.json()[field]} == {str(note.id)}
    exported = await http.get("/api/memories/export", params={"actor": writer})
    assert exported.status_code == 200, exported.text
    assert {json.loads(line)["id"] for line in exported.text.splitlines()} == {str(note.id)}
    if actor:
        by_owner = await http.get("/api/memories/browse", params={"actor": "alice"})
        assert by_owner.json()["total"] == 0


async def test_entity_details_can_change_atomically_and_graph_uses_the_shared_filter(env):
    note = await env["seed"]("Atlas note", scope="project")
    other = await env["seed"]("Unrelated note", scope="project")
    async with env["sessions"]() as db:
        entity, _ = await find_or_create_entity(
            "Atlas", "organization", db, MockEmbeddingService(), tenant_id=TENANT, owner_id="alice",
        )
        await create_mentions_relationship(note.id, entity.id, db, tenant_id=TENANT)

    http = env["http"]
    filtered = await http.get("/api/graph/all", params={"entity": str(entity.id)})
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["total"] == 1
    assert {row["id"] for row in filtered.json()["nodes"]} == {str(note.id)}
    assert str(other.id) not in filtered.text

    response = await http.patch(f"/api/entities/{entity.id}", json={
        "entity_type": "object", "aliases": ["Atlas arm"],
    })
    assert response.status_code == 200, response.text
    assert response.json()["entity_type"] == "object"
    async with env["sessions"]() as db:
        changed = await db.get(MemoryNode, entity.id)
        events = (await db.execute(select(AuditLog).where(
            AuditLog.memory_id == entity.id, AuditLog.event_type == "entity.updated",
        ))).scalars().all()
        assert changed.branch_type == "entity:object"
        assert changed.metadata_["aliases"] == ["Atlas arm"]
        assert len(events) == 1

    def broken_audit(db, **kwargs):
        db.add(AuditLog(event_type=None, actor_id="alice", driver_id="alice", scope="entity",
                        owner_id="alice", memory_id=entity.id, decision="allowed", tenant_id=TENANT))

    with patch("memoryhub_core.services.entity.stage_event", side_effect=broken_audit):
        with pytest.raises(Exception, match="not-null|NotNullViolation|NOT NULL"):
            await http.patch(f"/api/entities/{entity.id}", json={"aliases": ["Failed edit"]})
    async with env["sessions"]() as db:
        unchanged = await db.get(MemoryNode, entity.id)
        assert unchanged.metadata_["aliases"] == ["Atlas arm"]


async def test_graph_write_capabilities_match_node_policy_for_users_and_project_admins(env):
    org = await env["seed"]("Read-only organization policy", scope="organizational")
    original = await env["seed"]("Original project guidance")
    revised = await env["new_version"](original.id, "Revised project guidance")
    target = await env["seed"]("Relationship target")
    http = env["http"]
    expected = {str(org.id): False, str(original.id): False, str(revised.id): True, str(target.id): True}
    for name, role in (("alice", "user"), ("bob", "admin")):
        env["act_as"](name, role)
        graph = await http.get("/api/graph/all", params={"tab": "all"})
        assert graph.status_code == 200, graph.text
        assert {node["id"]: node["capabilities"]["write"] for node in graph.json()["nodes"]} == expected
        for node_id, writable in expected.items():
            hood = await http.get("/api/graph/neighbourhood", params={"focus": node_id, "tab": "all"})
            assert hood.status_code == 200, hood.text
            assert hood.json()["focus"]["capabilities"]["write"] is writable
    # The administrator advertised as writable above really can create a link.
    linked = await http.post("/api/relationships", json={
        "source_id": str(revised.id), "target_id": str(target.id), "relationship_type": "related_to",
    })
    assert linked.status_code == 201, linked.text
    env["act_as"]("alice")
    refused = await http.post("/api/relationships", json={
        "source_id": str(org.id), "target_id": str(target.id), "relationship_type": "related_to",
    })
    assert refused.status_code == 404, refused.text


@pytest.mark.parametrize("bulk", [False, True])
async def test_delete_capability_checks_other_authors_in_the_version_chain(env, bulk):
    http = env["http"]
    original = await env["seed"]("Carol's shared note", owner="carol", actor="carol")
    edited = await http.post(f"/api/memory/{original.id}/versions", json={"content": "Alice's shared revision"})
    assert edited.status_code == 201, edited.text
    current = edited.json()["id"]
    context = await http.get(f"/api/memory/{current}/context")
    assert context.status_code == 200, context.text
    assert context.json()["memory"]["can_delete"] is False
    browse = await http.get("/api/memories/browse")
    row = next(item for item in browse.json()["items"] if item["id"] == current)
    assert row["can_delete"] is False

    async def remove():
        return (await http.post("/api/memories/bulk", json={"action": "delete", "ids": [current]})
                if bulk else await http.delete(f"/api/memory/{current}"))

    refused = await remove()
    assert refused.status_code == 403, refused.text
    assert (await env["fetch"](original.id)).deleted_at is None
    assert (await env["fetch"](uuid.UUID(current))).deleted_at is None
    env["act_as"]("carol")
    context = await http.get(f"/api/memory/{current}/context")
    assert context.json()["memory"]["can_delete"] is True
    removed = await remove()
    assert removed.status_code == (200 if bulk else 204), removed.text
    assert (await env["fetch"](original.id)).deleted_at is not None


@pytest.mark.parametrize("bulk", [False, True])
@pytest.mark.parametrize("depth", [1, 2])
async def test_delete_capability_checks_live_descendants_and_ignores_deleted_ones(env, bulk, depth):
    http = env["http"]
    parent = await env["seed"]("Shared parent", owner="alice", actor="alice")
    branch_parent = parent
    if depth == 2:
        branch_parent = await env["seed"]("Nested evidence", owner="alice", actor="alice",
                                          parent=parent.id, branch="evidence")
    child = await env["seed"]("Carol's branch", owner="carol", actor="carol",
                              parent=branch_parent.id, branch="evidence")
    context = await http.get(f"/api/memory/{parent.id}/context")
    assert context.json()["memory"]["can_delete"] is False
    env["act_as"]("carol")
    removed = await http.delete(f"/api/memory/{child.id}")
    assert removed.status_code == 204, removed.text
    original_deleted_at = (await env["fetch"](child.id)).deleted_at
    env["act_as"]("alice")
    context = await http.get(f"/api/memory/{parent.id}/context")
    assert context.json()["memory"]["can_delete"] is True
    removed = (await http.post("/api/memories/bulk", json={"action": "delete", "ids": [str(parent.id)]})
               if bulk else await http.delete(f"/api/memory/{parent.id}"))
    assert removed.status_code == (200 if bulk else 204), removed.text
    assert (await env["fetch"](parent.id)).deleted_at is not None
    assert (await env["fetch"](child.id)).deleted_at == original_deleted_at


async def test_project_focus_requires_live_membership_without_hiding_shared_content(env):
    http = env["http"]
    shared = await env["seed"]("Shared deployment guide", owner="carol", actor="carol")
    app.dependency_overrides[get_settings] = lambda: Settings(
        ui_tenant_id=TENANT, valkey_url="redis://focus.test/0",
    )
    focus = AsyncMock()
    focus.read_focus_history.return_value = [{"focus": "Current deployment work"}]
    with patch("src.human_adapters._cached_valkey_client", return_value=focus) as valkey:
        env["act_as"]("dana", "admin")
        response = await http.get("/api/projects/atlas-p")
        assert response.status_code == 200, response.text
        assert response.json()["focus_history"] is None
        assert response.json()["focus_available"] is False
        assert len(response.json()["members_list"]) == 3
        valkey.assert_not_called()

        env["act_as"]("alice")
        response = await http.get("/api/projects/atlas-p")
        assert response.status_code == 200, response.text
        assert response.json()["focus_history"] == [{"focus": "Current deployment work", "count": 1}]
        assert response.json()["focus_available"] is True
        memory = await http.get(f"/api/memory/{shared.id}")
        assert memory.status_code == 200, memory.text
        assert memory.json()["content"] == "Shared deployment guide"


@pytest.mark.parametrize("action", ["block", "quarantine", "reject_with_pointer"])
async def test_blocked_version_leaves_memory_and_audit_unchanged(env, action):
    http = env["http"]
    memory = await env["seed"]("Allowed original content", scope="user", owner="alice-agent")
    async with env["sessions"]() as db:
        db.add(CuratorRule(
            name="owner-content-policy", trigger="on_write", tier="regex",
            config={"pattern": "FORBIDDEN_CONTENT"}, action=action, layer="user",
            owner_id="alice-agent", tenant_id=TENANT, priority=5,
        ))
        await db.commit()

    response = await http.post(f"/api/memory/{memory.id}/versions", json={"content": "FORBIDDEN_CONTENT"})
    assert response.status_code == 409, response.text
    with pytest.raises(CurationBlockedError):
        await env["new_version"](memory.id, "FORBIDDEN_CONTENT")
    async with env["sessions"]() as db:
        versions = (await db.execute(select(MemoryNode).where(
            MemoryNode.tenant_id == TENANT, MemoryNode.logical_id == memory.logical_id,
        ))).scalars().all()
        assert len(versions) == 1
        assert versions[0].content == "Allowed original content" and versions[0].is_current
        audit = (await db.execute(select(AuditLog).where(
            AuditLog.tenant_id == TENANT, AuditLog.event_type == "memory.update",
        ))).scalars().all()
        assert audit == []


@pytest.mark.parametrize("mode", ["single", "bulk", "core"])
async def test_all_delete_paths_preserve_deleted_bridges_and_reach_live_descendants(env, mode):
    root = await env["seed"]("Shared root", scope="user", actor="alice")
    bridge = await env["seed"]("Deleted bridge", scope="user", owner="carol", parent=root.id, branch="evidence")
    leaf = await env["seed"]("Live leaf", scope="user", parent=bridge.id, branch="evidence")
    original = datetime(2020, 1, 1, tzinfo=UTC)
    async with env["sessions"]() as db:
        retired = await db.get(MemoryNode, bridge.id)
        retired.deleted_at, retired.is_current = original, False
        await db.commit()
    if mode == "core":
        async with env["sessions"]() as db:
            result = await delete_memory(root.id, db, tenant_id=TENANT)
            assert result["total_deleted"] == 2
    elif mode == "single":
        response = await env["http"].delete(f"/api/memory/{root.id}")
        assert response.status_code == 204, response.text
    else:
        response = await env["http"].post("/api/memories/bulk", json={"action": "delete", "ids": [str(root.id)]})
        assert response.status_code == 200, response.text
    assert (await env["fetch"](bridge.id)).deleted_at == original
    assert (await env["fetch"](root.id)).deleted_at is not None
    assert (await env["fetch"](leaf.id)).deleted_at is not None


@pytest.mark.parametrize("mode", ["single", "bulk", "core"])
async def test_all_delete_paths_reject_invalid_relationships_without_changes(env, mode):
    root = await env["seed"]("Shared root", scope="user", actor="alice")
    target = await env["seed"]("Shared target", scope="user", actor="alice")
    async with env["sessions"]() as db:
        db.add(MemoryRelationship(
            source_id=root.id, target_id=target.id, relationship_type="related_to",
            tenant_id="corrupt-other-tenant", created_by="alice",
        ))
        await db.commit()
    if mode == "core":
        async with env["sessions"]() as db:
            with pytest.raises(RelationshipBoundaryError):
                await delete_memory(root.id, db, tenant_id=TENANT)
    elif mode == "single":
        response = await env["http"].delete(f"/api/memory/{root.id}")
        assert response.status_code == 409, response.text
    else:
        response = await env["http"].post("/api/memories/bulk", json={"action": "delete", "ids": [str(root.id)]})
        assert response.status_code == 409, response.text
    assert (await env["fetch"](root.id)).deleted_at is None


@pytest.mark.parametrize("size", [1, 10])
async def test_project_lists_share_counts_and_query_count_does_not_grow_with_projects(env, size):
    names = [f"batch-{uuid.uuid4().hex[:12]}" for _ in range(size)]
    await env["seed"]("Current shared note")
    hidden = await env["seed"]("Already deleted shared note")
    async with env["sessions"]() as db:
        retired = await db.get(MemoryNode, hidden.id)
        retired.deleted_at = datetime.now(UTC)
        # Even legacy rows retaining is_current must be excluded consistently.
        for name in names:
            await create_project(db, ActorContext("alice", TENANT, administers=True, via="dashboard"), name)
        await db.commit()
    statements = []

    def count(_conn, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    engine = env["sessions"].kw["bind"]
    event.listen(engine.sync_engine, "before_cursor_execute", count)
    try:
        http = await env["http"].get("/api/projects")
        assert http.status_code == 200, http.text
        # Projects, members, memory counts, campaigns, owner roles, own stats, teams.
        assert len(statements) == 7
        statements.clear()
        async with env["sessions"]() as db:
            core = await list_projects_for_tenant(db, TENANT, "alice", include_all_open=True)
        assert len(statements) == 3
        human_counts = {row["name"]: row["memories"] for row in http.json()["items"]}
        assert human_counts == {row["name"]: row["memory_count"] for row in core}
        assert human_counts["atlas-p"] == 1
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count)
        async with env["sessions"]() as db:
            await db.execute(delete(ProjectMembership).where(ProjectMembership.project_id.in_(names)))
            await db.execute(delete(Project).where(Project.name.in_(names)))
            await db.commit()


async def test_bulk_delete_parent_after_a_branch_was_deleted(env):
    http = env["http"]
    parent = await env["seed"]("Parent", scope="user", owner="alice")
    removed = await env["seed"]("Removed evidence", scope="user", owner="alice",
                                parent=parent.id, branch="evidence")
    live = await env["seed"]("Live evidence", scope="user", owner="alice",
                             parent=parent.id, branch="evidence")
    response = await http.delete(f"/api/memory/{removed.id}")
    assert response.status_code == 204, response.text
    original_deleted_at = (await env["fetch"](removed.id)).deleted_at

    response = await http.post("/api/memories/bulk", json={"action": "delete", "ids": [str(parent.id)]})
    assert response.status_code == 200, response.text
    assert response.json()["done"] == [str(parent.id)]
    for node in (parent, live):
        stored = await env["fetch"](node.id)
        assert stored.deleted_at is not None and not stored.is_current
    assert (await env["fetch"](removed.id)).deleted_at == original_deleted_at


async def test_no_admin_path_reveals_personal_or_unsupported_enterprise_memory(env):
    http, seed, act_as = env["http"], env["seed"], env["act_as"]
    personal = await seed("Dana private salary note", scope="user", owner="dana", actor="dana", weight=0.9)
    await env["new_version"](personal.id, "Dana private salary note, revised")
    shared = await seed("Atlas gripper torque limit is 11.5 Nm", weight=0.9)
    org = await seed("All deploys need a change ticket", scope="organizational", owner="admin", actor="admin")
    enterprise = await seed("Unsupported enterprise salary policy", scope="enterprise", owner="admin", actor="admin")
    async with env["sessions"]() as db:
        private_entity, _ = await find_or_create_entity(
            "Dana private medical contact", "person", db, MockEmbeddingService(), tenant_id=TENANT, owner_id="dana",
        )
        db.add(MemoryRelationship(source_id=personal.id, target_id=private_entity.id,
                                  relationship_type="mentions", created_by="dana", tenant_id=TENANT))
        for src, dst in ((personal.id, shared.id), (shared.id, org.id), (enterprise.id, shared.id)):
            db.add(MemoryRelationship(source_id=src, target_id=dst, relationship_type="related_to",
                                      created_by="dana", tenant_id=TENANT))
        # A personal curation rule: its name and pattern are personal data too.
        db.add(CuratorRule(name="dana-private-rule", trigger="on_write", tier="regex",
                           config={"pattern": "salary"}, action="flag", layer="user",
                           owner_id="dana", tenant_id=TENANT, priority=5, edited_by="dana"))
        await db.commit()

    act_as("admin", "admin")
    leaks = (str(personal.id), str(private_entity.id), str(enterprise.id),
             "dana", "Dana private", "Unsupported enterprise")
    checks = {
        "stats": await http.get("/api/stats"),
        "nav-counts": await http.get("/api/nav-counts"),
        "graph": await http.get("/api/graph/all"),
        "legacy graph": await http.get("/api/graph"),
        "graph search": await http.get("/api/graph/search", params={"q": "salary"}),
        "browse": await http.get("/api/memories/browse", params={"tab": "all", "per_page": 100}),
        "browse text": await http.get("/api/memories/browse", params={"q": "salary", "mode": "text"}),
        "export": await http.get("/api/memories/export", params={"tab": "all"}),
        "search": await http.post("/api/search", json={"query": "salary note"}),
        "contradictions": await http.get("/api/contradictions"),
        "entities": await http.get("/api/entities"),
        "rules": await http.get("/api/rules"),
        "personal rules": await http.get("/api/rules", params={"layer": "user"}),
    }
    with patch("src.routes._admin_request", new_callable=AsyncMock, return_value=_Clients()):
        checks["users"] = await http.get("/api/users")
    for name, response in checks.items():
        # Entities are not an admin view at all (403); every other path answers without the memory.
        assert response.status_code in ((403,) if name == "entities" else (200,)), (name, response.text[:200])
        for leak in leaks:
            assert leak not in response.text, f"{name} reveals {leak!r}"

    for path in (f"/api/memory/{personal.id}", f"/api/memory/{personal.id}/history",
                 f"/api/memory/{personal.id}/context", f"/api/graph/neighbourhood?focus={personal.id}",
                 f"/api/memory/{private_entity.id}", f"/api/memory/{private_entity.id}/context",
                 f"/api/memory/{enterprise.id}", f"/api/memory/{enterprise.id}/history",
                 f"/api/memory/{enterprise.id}/context", f"/api/graph/neighbourhood?focus={enterprise.id}"):
        response = await http.get(path)
        assert response.status_code == 404, path
        assert "dana" not in response.text

    stats = checks["stats"].json()
    assert not {"user", "enterprise"} & {row["scope"] for row in stats["scope_counts"]}
    assert stats["total_memories"] == 2
    graph = checks["graph"].json()
    assert {n["id"] for n in graph["nodes"]} == {str(shared.id), str(org.id)}
    assert all(str(personal.id) not in (e["source"], e["target"]) for e in graph["edges"])

    assert (await http.delete(f"/api/memory/{enterprise.id}")).status_code == 403
    assert (await http.post("/api/memories/bulk", json={
        "action": "quarantine", "ids": [str(enterprise.id)],
    })).status_code == 404
    assert (await env["fetch"](enterprise.id)).status == "active"

    # The owner still sees it all.
    act_as("alice")
    assert str(personal.id) not in (await http.get("/api/memories/browse", params={"tab": "all"})).text
    act_as("dana")
    mine = await http.get("/api/memories/browse", params={"tab": "all"})
    assert str(personal.id) in mine.text
    assert "dana-private-rule" in (await http.get("/api/rules")).text
    assert (await http.get(f"/api/memory/{enterprise.id}")).json()["content"] == enterprise.content


async def test_admin_sees_no_individual_activity(env):
    """No per-person counts, last-active times, recent-activity authors or per-person filters (#667)."""
    http, seed, act_as = env["http"], env["seed"], env["act_as"]
    await seed("Atlas gripper torque limit is 11.5 Nm", owner="alice", actor="alice")
    await seed("Atlas camera mount moved to rail B", owner="carol", actor="carol")

    act_as("admin", "admin")
    with patch("src.routes._admin_request", new_callable=AsyncMock, return_value=_Clients()):
        users = await http.get("/api/users")
    assert users.status_code == 200
    assert all(u["memory_count"] is None and u["last_active"] is None for u in users.json())

    browse = (await http.get("/api/memories/browse", params={"tab": "all"})).json()
    assert browse["total"] == 2
    assert browse["facets"]["writers"] == []
    by_owner = (await http.get("/api/memories/browse", params={"q": "alice", "mode": "metadata"})).json()
    assert by_owner["total"] == 0
    graph_by_owner = (await http.get("/api/graph/all", params={"q": "alice", "mode": "metadata"})).json()
    assert graph_by_owner["total"] == 0

    stats = (await http.get("/api/stats")).json()
    assert stats["recent_activity"] and all(a["owner_id"] is None for a in stats["recent_activity"])

    for response in (
        await http.get("/api/memories/browse", params={"actor": "alice"}),
        await http.get("/api/graph/all", params={"actor": "alice"}),
        await http.get("/api/memories/export", params={"actor": "alice"}),
        await http.get("/api/graph", params={"owner_id": "alice"}),
        await http.post("/api/search", json={"query": "gripper", "identity": "alice"}),
    ):
        assert response.status_code == 403, response.request.url

    # A user still sees their own activity.
    act_as("alice")
    mine = (await http.get("/api/memories/browse", params={"tab": "all"})).json()
    assert {"value": "alice", "count": 1} in mine["facets"]["writers"]
    assert (await http.get("/api/memories/browse", params={"actor": "alice"})).status_code == 200


async def test_admin_memory_attribution_is_redacted_across_projections(env):
    http, seed = env["http"], env["seed"]
    shared = await seed("Gripper torque specification", weight=0.9)
    other = await seed("Camera mount specification", owner="carol", actor="carol", weight=0.9)
    await seed("Supporting evidence", parent=shared.id, branch="evidence")
    async with env["sessions"]() as db:
        db.add(MemoryRelationship(source_id=shared.id, target_id=other.id, relationship_type="related_to",
                                  created_by="carol", tenant_id=TENANT))
        db.add(ContradictionReport(memory_id=shared.id, observed_behavior="Conflicting measurement",
                                   confidence=0.9, reporter="carol", tenant_id=TENANT))
        policy = CuratorRule(name="Shared policy", trigger="on_write", tier="regex", config={}, action="flag",
                             layer="organizational", tenant_id=TENANT, priority=5, edited_by="carol")
        db.add(policy)
        await db.commit()
        policy_id = policy.id
    env["act_as"]("admin", "admin")
    paths = ["/api/graph", "/api/graph/all", "/api/stats", "/api/memories/browse", "/api/memories/export",
             "/api/contradictions", "/api/rules", f"/api/rules/{policy_id}/history",
             f"/api/memory/{shared.id}", f"/api/memory/{shared.id}/history", f"/api/memory/{shared.id}/context",
             f"/api/graph/neighbourhood?focus={shared.id}"]
    responses = [await http.get(path) for path in paths]
    responses.append(await http.post("/api/search", json={"query": "specification"}))
    for response in responses:
        assert response.status_code == 200, (response.request.url, response.text)
        for identity in ("alice", "carol"):
            assert identity not in response.text, (response.request.url, identity)
    env["act_as"]("alice")
    response = await http.get(f"/api/memory/{shared.id}/context")
    assert response.status_code == 200 and response.json()["memory"]["owner_id"] == "alice"


async def test_report_capabilities_match_mutations_with_redacted_authors(env):
    own = await env["seed"]("Admin-authored procedure", owner="admin", actor="admin")
    other = await env["seed"]("Member-authored procedure")
    async with env["sessions"]() as db:
        reports = [ContradictionReport(memory_id=memory.id, observed_behavior=label,
                                       confidence=0.9, reporter=reporter, tenant_id=TENANT)
                   for memory, reporter, label in (
                       (own, "carol", "Own memory"), (other, "admin", "Own report"),
                       (other, "carol", "Independent report"),
                   )]
        db.add_all(reports)
        await db.commit()
    env["act_as"]("admin", "admin")
    http = env["http"]
    response = await http.get("/api/contradictions")
    assert response.status_code == 200, response.text
    rows = {row["id"]: row for row in response.json()}
    for report, allowed in zip(reports, (False, False, True), strict=True):
        row = rows[str(report.id)]
        assert row["reporter"] is None and row["can_resolve"] is allowed
        mutation = await http.patch(f"/api/contradictions/{report.id}", json={"resolved": True})
        assert mutation.status_code == (200 if allowed else 403), mutation.text
        if allowed:
            assert mutation.json()["can_resolve"] is True


async def test_contradiction_mutation_and_audit_are_atomic(env):
    memory = await env["seed"]("Contradiction audit atomicity")
    async with env["sessions"]() as db:
        resolved_report = ContradictionReport(
            memory_id=memory.id,
            observed_behavior="The operator used Docker",
            confidence=0.9,
            reporter="carol",
            tenant_id=TENANT,
        )
        failed_report = ContradictionReport(
            memory_id=memory.id,
            observed_behavior="The operator used another image",
            confidence=0.8,
            reporter="carol",
            tenant_id=TENANT,
        )
        db.add_all([resolved_report, failed_report])
        await db.commit()

    env["act_as"]("admin", "admin")
    http = env["http"]
    response = await http.patch(f"/api/contradictions/{resolved_report.id}", json={"resolved": True})
    assert response.status_code == 200, response.text

    async with env["sessions"]() as db:
        persisted = await db.get(ContradictionReport, resolved_report.id)
        audit = (await db.execute(select(AuditLog).where(
            AuditLog.memory_id == memory.id,
            AuditLog.event_type == "memory.contradiction_resolved",
        ))).scalars().all()
        assert persisted.resolved is True
        assert len(audit) == 1

    with patch("src.human_adapters.stage_event", side_effect=RuntimeError("audit insert failed")):
        with pytest.raises(RuntimeError, match="audit insert failed"):
            await http.patch(f"/api/contradictions/{failed_report.id}", json={"resolved": True})

    async with env["sessions"]() as db:
        persisted = await db.get(ContradictionReport, failed_report.id)
        audit = (await db.execute(select(AuditLog).where(
            AuditLog.memory_id == memory.id,
            AuditLog.event_type == "memory.contradiction_resolved",
        ))).scalars().all()
        assert persisted.resolved is False
        assert all(row.event_metadata.get("report_id") != str(failed_report.id) for row in audit)


async def test_http_contradiction_review_rejects_soft_deleted_memory(env):
    memory = await env["seed"]("Deleted contradiction target")
    async with env["sessions"]() as db:
        report = ContradictionReport(
            memory_id=memory.id,
            observed_behavior="The operator used another image",
            confidence=0.8,
            reporter="carol",
            tenant_id=TENANT,
        )
        db.add(report)
        target = await db.get(MemoryNode, memory.id)
        target.deleted_at = datetime.now(UTC)
        await db.commit()
        report_id = report.id

    env["act_as"]("admin", "admin")
    response = await env["http"].patch(f"/api/contradictions/{report_id}", json={"resolved": True})
    assert response.status_code == 404, response.text

    async with env["sessions"]() as db:
        persisted = await db.get(ContradictionReport, report_id)
        assert persisted.resolved is False


async def test_parent_versioning_skips_retired_and_deleted_branches(env):
    http = env["http"]
    parent = await env["seed"]("Original specification")
    branch = await http.post(f"/api/memory/{parent.id}/branches",
                             json={"branch_type": "evidence", "content": "Original evidence"})
    assert branch.status_code == 201, branch.text
    revised = await http.post(f"/api/memory/{branch.json()['id']}/versions", json={"content": "Revised evidence"})
    assert revised.status_code == 201, revised.text
    removed = await env["seed"]("Removed evidence", parent=parent.id, branch="evidence")
    deleted = await http.delete(f"/api/memory/{removed.id}")
    assert deleted.status_code == 204, deleted.text
    context = await http.get(f"/api/memory/{parent.id}/context")
    assert [row["id"] for row in context.json()["branches"]] == [revised.json()["id"]]
    detail = await http.get(f"/api/memory/{parent.id}")
    assert detail.json()["children_count"] == 1
    browse = await http.get("/api/memories/browse")
    row = next(item for item in browse.json()["items"] if item["id"] == str(parent.id))
    assert row["branch_count"] == 1
    updated = await http.post(f"/api/memory/{parent.id}/versions", json={"content": "Revised specification"})
    assert updated.status_code == 201, updated.text
    async with env["sessions"]() as db:
        children = (await db.execute(select(MemoryNode).where(
            MemoryNode.parent_id == uuid.UUID(updated.json()["id"]),
        ))).scalars().all()
    assert len(children) == 1
    assert children[0].content == "Revised evidence"
    assert children[0].scope_id == "atlas-p" and children[0].is_current
    old_context = await http.get(f"/api/memory/{parent.id}/context")
    assert old_context.json()["branches"] == []
    for path in ("/api/memories/browse", "/api/graph/all"):
        for selection in ({"branch_type": "evidence"}, {"flag": "has_branches"}):
            filtered = await http.get(path, params={"tab": "all", **selection})
            assert filtered.status_code == 200, filtered.text
            rows = filtered.json().get("items", filtered.json().get("nodes"))
            assert {item["id"] for item in rows} == {updated.json()["id"]}
    browse = await http.get("/api/memories/browse", params={"tab": "all"})
    old = next(item for item in browse.json()["items"] if item["id"] == str(parent.id))
    assert old["branch_count"] == 0


@pytest.mark.parametrize("role", ["user", "admin"])
@pytest.mark.parametrize("filters, selected", [
    ({"domain": "robotics"}, {"project", "personal", "org"}),
    ({"min_weight": "0.8"}, {"project", "personal"}),
    ({"q": "gripper", "mode": "text"}, {"project", "personal"}),
])
async def test_browse_graph_and_export_share_authorized_selection(env, role, filters, selected):
    rows = {
        "project": await env["seed"]("Gripper calibration", actor="alice", weight=0.9),
        "personal": await env["seed"]("Private gripper preference", scope="user", owner="alice", weight=0.8),
        "org": await env["seed"]("Deployment policy", scope="organizational", owner="admin", weight=0.7),
        "hidden": await env["seed"]("Dana private gripper preference", scope="user", owner="dana", weight=0.95),
    }
    async with env["sessions"]() as db:
        for row in rows.values():
            node = await db.get(MemoryNode, row.id)
            node.domains = ["robotics"]
        await db.commit()
    env["act_as"]("alice" if role == "user" else "admin", role)
    expected = {str(rows[key].id) for key in selected if key != "personal" or role == "user"}
    http = env["http"]
    params = {"tab": "current", **filters}
    browse = await http.get("/api/memories/browse", params=params)
    graph = await http.get("/api/graph/all", params=params)
    exported = await http.get("/api/memories/export", params=params)
    for response in (browse, graph, exported):
        assert response.status_code == 200, response.text
        assert str(rows["hidden"].id) not in response.text
    assert {item["id"] for item in browse.json()["items"]} == expected
    assert browse.json()["total"] == len(expected)
    assert {item["id"] for item in graph.json()["nodes"]} == expected
    assert graph.json()["total"] == len(expected)
    export_rows = (list(csv.DictReader(io.StringIO(exported.text))) if role == "admin"
                   else [json.loads(line) for line in exported.text.splitlines()])
    assert {item["id"] for item in export_rows} == expected
