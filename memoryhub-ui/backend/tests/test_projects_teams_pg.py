"""Projects, roles, archive state, campaigns and teams against PostgreSQL.

Grants are loaded from the database on every request, as in production, so
role and archive changes are seen by the next request and by the live
recheck inside each mutation.

    podman compose -f tests/integration/compose.yaml up -d
    cd memoryhub-ui/backend && pytest tests/test_projects_teams_pg.py
"""

from __future__ import annotations

import asyncio
import uuid
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from memoryhub_core.authorization.actor import ActorContext
from memoryhub_core.exceptions import LastAdminError, LastOwnerError, ProjectAccessDeniedError, ProjectReadOnlyError
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.campaign import Campaign, CampaignMembership
from memoryhub_core.models.contradiction import ContradictionReport
from memoryhub_core.models.project import Project, ProjectMembership
from memoryhub_core.models.schemas import MemoryNodeCreate
from memoryhub_core.models.team import Team, TeamProject
from memoryhub_core.queries.identities import load_human_grants
from memoryhub_core.services import project_governance
from memoryhub_core.services.embeddings import MockEmbeddingService
from memoryhub_core.services.memory import create_memory
from memoryhub_core.services.project import ensure_project_membership
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.authorization import Access, Principal, get_access
from src.config import Settings, get_settings
from src.database import get_db
from src.human_adapters import get_embedding_service
from src.main import app
from tests.test_admin_privacy_pg import database  # noqa: F401

TENANT = "tenant-teams"
OTHER = "tenant-teams-other"
PROJECTS = ("orbit-p", "lantern-p", "closed-p", "foreign-p")
ADMINS = {"owner1", "manager1", "manager2"}
USERS = {"carol", "vera", "dana", "erin"}


@pytest.fixture
async def pt(database):  # noqa: F811
    """orbit-p: owner1 owner, manager1 manager, carol contributor, vera viewer.

    lantern-p: open, manager2 the only manager. closed-p: invite-only,
    manager1 manager. foreign-p lives in another tenant.
    """
    async with database.begin() as conn:
        for table in ("audit_log", "contradiction_reports", "memory_relationships", "memory_nodes"):
            await conn.execute(text(f"delete from {table} where tenant_id in (:t, :o)"), {"t": TENANT, "o": OTHER})
        await conn.execute(text("delete from teams where tenant_id in (:t, :o)"), {"t": TENANT, "o": OTHER})
        await conn.execute(text("delete from campaigns where tenant_id in (:t, :o)"), {"t": TENANT, "o": OTHER})
        for table in ("campaign_memberships", "team_projects", "project_memberships"):
            await conn.execute(text(f"delete from {table} where project_id = any(:p)"), {"p": list(PROJECTS)})
        await conn.execute(text("delete from projects where name = any(:p)"), {"p": list(PROJECTS)})
    sessions = async_sessionmaker(database, expire_on_commit=False)
    async with sessions() as db:
        db.add_all([
            Project(name="orbit-p", tenant_id=TENANT, created_by="owner1", memory_quota=4),
            Project(name="lantern-p", tenant_id=TENANT, created_by="manager2"),
            Project(name="closed-p", tenant_id=TENANT, created_by="manager1", invite_only=True),
            Project(name="foreign-p", tenant_id=OTHER, created_by="owner1"),
        ])
        await db.flush()
        for project, user, role in (
            ("orbit-p", "owner1", "owner"), ("orbit-p", "manager1", "admin"),
            ("orbit-p", "carol", "member"), ("orbit-p", "vera", "viewer"),
            ("lantern-p", "manager2", "admin"), ("closed-p", "manager1", "admin"),
            ("foreign-p", "owner1", "owner"),
        ):
            db.add(ProjectMembership(project_id=project, user_id=user, role=role, joined_by="seed"))
        active = Campaign(name="spring-cleanup", tenant_id=TENANT, status="active")
        done = Campaign(name="old-cleanup", tenant_id=TENANT, status="completed")
        foreign = Campaign(name="foreign-cleanup", tenant_id=OTHER, status="active")
        db.add_all([active, done, foreign])
        await db.commit()
    embedding = MockEmbeddingService()
    who = {"name": "carol"}

    async def db_dep():
        async with sessions() as session:
            yield session

    async def access_dep():
        name = who["name"]
        principal = Principal(name, "admin" if name in ADMINS else "user", TENANT)
        async with sessions() as session:
            return await load_human_grants(session, Access(principal=principal, moderation_scopes={"project"}))

    app.dependency_overrides[get_db] = db_dep
    app.dependency_overrides[get_access] = access_dep
    app.dependency_overrides[get_settings] = lambda: Settings(
        ui_tenant_id=TENANT, embedding_url="mock", mcp_server_url="http://127.0.0.1:9/",
        ui_admin_users=",".join(sorted(ADMINS)), ui_allowed_users=",".join(sorted(USERS)),
    )
    app.dependency_overrides[get_embedding_service] = lambda: embedding

    def act_as(name: str) -> None:
        who["name"] = name

    async def seed(content: str, *, project="orbit-p", actor="carol"):
        async with sessions() as db:
            created, _ = await create_memory(MemoryNodeCreate(
                content=content, scope="project", scope_id=project, owner_id=actor, actor_id=actor,
            ), db, embedding, tenant_id=TENANT, skip_curation=True)
            return created

    async def scalar(stmt):
        async with sessions() as db:
            return (await db.execute(stmt)).scalars().all()

    async def events(event_type: str):
        return await scalar(select(AuditLog).where(AuditLog.tenant_id == TENANT, AuditLog.event_type == event_type))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield {"http": http, "act_as": act_as, "seed": seed, "sessions": sessions, "scalar": scalar,
               "events": events, "campaigns": {"active": active.id, "done": done.id, "foreign": foreign.id}}
    app.dependency_overrides.clear()


def _write(project: str, content: str = "A project note") -> dict:
    return {"content": content, "scope": "project", "scope_id": project}


async def test_role_names_match_what_is_enforced(pt):
    http = pt["http"]
    roles = (await http.get("/api/project-roles")).json()["items"]
    assert [(r["role"], r["label"]) for r in roles] == [
        ("owner", "Owner"), ("admin", "Project manager"), ("member", "Contributor"), ("viewer", "Viewer"),
    ]
    pt["act_as"]("vera")
    row = next(p for p in (await http.get("/api/projects", params={"mine": True})).json()["items"])
    assert (row["my_role"], row["my_role_label"], row["can_write"]) == ("viewer", "Viewer", False)
    assert (await http.post("/api/memories", json=_write("orbit-p"))).status_code == 403
    pt["act_as"]("carol")
    assert (await http.post("/api/memories", json=_write("orbit-p"))).status_code == 201
    # The agent write path refuses the same viewer grant.
    async with pt["sessions"]() as db:
        with pytest.raises(ProjectReadOnlyError):
            await ensure_project_membership(db, "orbit-p", "vera", TENANT)


async def test_only_project_managers_change_settings_and_roles(pt):
    http = pt["http"]
    body = {"description": "Orbit work", "memory_quota": 10, "memory_policy": {"agent_loading": "eager"}}
    for name in ("carol", "vera", "manager2"):
        pt["act_as"](name)
        assert (await http.patch("/api/projects/orbit-p", json=body)).status_code == 403, name
        assert (await http.patch("/api/projects/orbit-p/members/carol", json={"role": "viewer"})).status_code == 403
    pt["act_as"]("manager1")
    updated = await http.patch("/api/projects/orbit-p", json=body)
    assert updated.status_code == 200, updated.text
    assert updated.json()["memory_policy"] == {"agent_loading": "eager"}
    bad_policy = {"memory_policy": {"agent_loading": "x"}}
    assert (await http.patch("/api/projects/orbit-p", json=bad_policy)).status_code == 422
    assert (await http.patch("/api/projects/orbit-p", json={"memory_quota": 0})).status_code == 422
    [event] = await pt["events"]("project.settings_changed")
    assert event.actor_id == "manager1" and set(event.event_metadata["changes"]) == set(body)

    changed = await http.patch("/api/projects/orbit-p/members/carol", json={"role": "viewer"})
    assert changed.json() == {"user_id": "carol", "role": "viewer", "role_label": "Viewer", "previous": "member"}
    pt["act_as"]("carol")
    assert (await http.post("/api/memories", json=_write("orbit-p"))).status_code == 403


async def test_ownership_is_granted_and_kept_by_owners(pt):
    http = pt["http"]
    pt["act_as"]("manager1")
    assert (await http.patch("/api/projects/orbit-p/members/carol", json={"role": "owner"})).status_code == 403
    assert (await http.patch("/api/projects/orbit-p/members/owner1", json={"role": "admin"})).status_code == 403
    assert (await http.delete("/api/projects/orbit-p/members/owner1")).status_code == 403
    pt["act_as"]("owner1")
    assert (await http.patch("/api/projects/orbit-p/members/owner1", json={"role": "admin"})).status_code == 409
    assert (await http.patch("/api/projects/orbit-p/members/carol", json={"role": "owner"})).status_code == 200
    assert (await http.patch("/api/projects/orbit-p/members/owner1", json={"role": "admin"})).status_code == 200
    detail = (await http.get("/api/projects/orbit-p")).json()
    assert detail["owners"] == ["carol"]
    assert detail["owner"] == "carol"
    assert detail["created_by"] == "owner1"
    assert detail["can_grant_owner"] is False
    pt["act_as"]("manager2")
    # Administrators never remove themselves through the roster route.
    assert (await http.delete("/api/projects/lantern-p/members/manager2")).status_code == 403
    assert (await http.patch("/api/projects/lantern-p/members/manager2", json={"role": "member"})).status_code == 409


async def test_archived_projects_are_read_only_and_show_who_archived(pt):
    http = pt["http"]
    pt["act_as"]("carol")
    assert (await http.post("/api/projects/orbit-p/archive")).status_code == 403
    pt["act_as"]("manager1")
    archived = await http.post("/api/projects/orbit-p/archive")
    assert archived.status_code == 200 and archived.json()["archived_by"] == "manager1"
    assert (await http.post("/api/projects/orbit-p/archive")).status_code == 409
    for call in (
        http.patch("/api/projects/orbit-p", json={"description": "late"}),
        http.post("/api/projects/orbit-p/members", json={"user_id": "dana"}),
        http.patch("/api/projects/orbit-p/members/carol", json={"role": "viewer"}),
        http.post("/api/projects/orbit-p/campaigns", json={"campaign_id": str(pt["campaigns"]["active"])}),
    ):
        response = await call
        assert response.status_code in (403, 409), response.text
    detail = (await http.get("/api/projects/orbit-p")).json()
    assert (detail["archived"], detail["archived_by"], detail["can_manage"], detail["can_archive"]) == (
        True, "manager1", False, True,
    )
    pt["act_as"]("carol")
    row = next(p for p in (await http.get("/api/projects")).json()["items"] if p["name"] == "orbit-p")
    assert (row["archived_by"], row["can_write"]) == ("manager1", False)
    assert (await http.post("/api/memories", json=_write("orbit-p"))).status_code == 403
    async with pt["sessions"]() as db:
        with pytest.raises(ProjectReadOnlyError):
            await ensure_project_membership(db, "orbit-p", "carol-agent", TENANT)
    pt["act_as"]("manager1")
    restored = await http.post("/api/projects/orbit-p/unarchive")
    assert restored.status_code == 200 and restored.json()["archived_by"] is None
    [event] = await pt["events"]("project.unarchived")
    assert event.event_metadata["archived_by"] == "manager1"
    pt["act_as"]("carol")
    assert (await http.post("/api/memories", json=_write("orbit-p"))).status_code == 201


async def test_delete_requires_confirmation_archive_owner_and_an_empty_project(pt):
    http = pt["http"]
    pt["act_as"]("owner1")
    assert (await http.post("/api/projects/orbit-p/delete", json={"confirm": "orbit-p"})).status_code == 409
    await http.post("/api/projects/orbit-p/archive")
    assert (await http.post("/api/projects/orbit-p/delete", json={"confirm": "orbit"})).status_code == 422
    pt["act_as"]("manager1")
    assert (await http.post("/api/projects/orbit-p/delete", json={"confirm": "orbit-p"})).status_code == 403
    note = await pt["seed"]("Still here")
    pt["act_as"]("owner1")
    assert (await http.post("/api/projects/orbit-p/delete", json={"confirm": "orbit-p"})).status_code == 409
    async with pt["sessions"]() as db:
        await db.execute(text("delete from memory_nodes where id = :i"), {"i": note.id})
        team = Team(tenant_id=TENANT, name="orbiters", created_by="owner1")
        db.add(team)
        await db.flush()
        db.add(TeamProject(team_id=team.id, project_id="orbit-p", linked_by="owner1"))
        db.add(CampaignMembership(campaign_id=pt["campaigns"]["active"], project_id="orbit-p", enrolled_by="owner1"))
        await db.commit()
    assert (await http.post("/api/projects/orbit-p/delete", json={"confirm": "orbit-p"})).status_code == 204
    assert await pt["scalar"](select(Project).where(Project.name == "orbit-p")) == []
    assert await pt["scalar"](select(ProjectMembership).where(ProjectMembership.project_id == "orbit-p")) == []
    [event] = await pt["events"]("project.deleted")
    assert event.event_metadata == {"project_id": "orbit-p", "via": "dashboard", "archived_by": "owner1",
                                    "members": 4, "campaigns": 1, "teams": 1}
    # A manager may delete an archived project that has no owner.
    pt["act_as"]("manager2")
    await http.post("/api/projects/lantern-p/archive")
    assert (await http.get("/api/projects/lantern-p")).json()["can_delete"] is True
    assert (await http.post("/api/projects/lantern-p/delete", json={"confirm": "lantern-p"})).status_code == 204


async def test_failed_audit_rolls_back_the_change(pt):
    pt["act_as"]("manager1")
    with patch("memoryhub_core.services.project_governance.stage_event", side_effect=RuntimeError("audit down")):
        with pytest.raises(RuntimeError):
            await pt["http"].post("/api/projects/orbit-p/archive")
    [project] = await pt["scalar"](select(Project).where(Project.name == "orbit-p"))
    assert project.archived_at is None


async def test_concurrent_demotions_keep_a_manager(pt, database):  # noqa: F811
    """Two managers demoting each other at once: the project lock serializes them."""
    async with pt["sessions"]() as db:
        await db.execute(text("update project_memberships set role = 'admin' where project_id = 'orbit-p' "
                              "and user_id = 'owner1'"))
        await db.commit()

    async def demote(actor: str, target: str):
        async with pt["sessions"]() as db:
            access = await load_human_grants(db, Access(principal=Principal(actor, "admin", TENANT)))
            await db.commit()
            await project_governance.set_member_role(db, ActorContext.from_access(access), "orbit-p", target, "member")
            await asyncio.sleep(0.2)
            await db.commit()

    results = await asyncio.gather(demote("owner1", "manager1"), demote("manager1", "owner1"),
                                   return_exceptions=True)
    assert sum(r is None for r in results) == 1
    assert any(isinstance(r, ProjectAccessDeniedError | LastAdminError) for r in results)
    roles = await pt["scalar"](select(ProjectMembership.role).where(ProjectMembership.project_id == "orbit-p",
                                                                   ProjectMembership.role.in_(("owner", "admin"))))
    assert len(roles) == 1


async def test_stats_count_only_the_callers_own_writes(pt):
    mine = await pt["seed"]("Carol's note")
    await pt["seed"]("Vera's earlier note", actor="vera")
    async with pt["sessions"]() as db:
        db.add(ContradictionReport(memory_id=mine.id, observed_behavior="differs", confidence=0.8,
                                   reporter="vera", tenant_id=TENANT))
        await db.commit()
    pt["act_as"]("carol")
    row = next(p for p in (await pt["http"].get("/api/projects")).json()["items"] if p["name"] == "orbit-p")
    assert row["stats"] == {"own_writes": 1, "quota_used": 0.5, "open_contradictions": 1, "agent_loading": None}
    pt["act_as"]("vera")
    row = next(p for p in (await pt["http"].get("/api/projects")).json()["items"] if p["name"] == "orbit-p")
    assert row["stats"]["own_writes"] == 1


async def test_join_and_leave_follow_project_policy(pt):
    http = pt["http"]
    pt["act_as"]("dana")
    names = {p["name"]: p for p in (await http.get("/api/projects")).json()["items"]}
    assert set(names) == {"orbit-p", "lantern-p"} and names["lantern-p"]["can_join"] is True
    assert (await http.post("/api/projects/closed-p/join")).status_code == 403
    assert (await http.post("/api/projects/foreign-p/join")).status_code == 404
    assert (await http.post("/api/projects/lantern-p/join")).status_code == 200
    assert (await http.post("/api/projects/lantern-p/join")).status_code == 409
    assert (await http.post("/api/memories", json=_write("lantern-p"))).status_code == 201
    assert (await http.delete("/api/projects/lantern-p/members/dana")).status_code == 204
    [left] = await pt["events"]("project.member_left")
    assert left.event_metadata["user_id"] == "dana"


async def test_campaign_enrollment_is_managed_per_project(pt):
    http, campaigns = pt["http"], pt["campaigns"]
    pt["act_as"]("carol")
    body = {"campaign_id": str(campaigns["active"])}
    assert (await http.post("/api/projects/orbit-p/campaigns", json=body)).status_code == 403
    listed = {c["name"]: c for c in (await http.get("/api/campaigns")).json()["items"]}
    assert set(listed) == {"spring-cleanup"}
    pt["act_as"]("manager1")
    assert (await http.post("/api/projects/orbit-p/campaigns", json=body)).status_code == 200
    assert (await http.post("/api/projects/orbit-p/campaigns", json=body)).status_code == 409
    done = {"campaign_id": str(campaigns["done"])}
    assert (await http.post("/api/projects/orbit-p/campaigns", json=done)).status_code == 409
    foreign = {"campaign_id": str(campaigns["foreign"])}
    assert (await http.post("/api/projects/orbit-p/campaigns", json=foreign)).status_code == 409
    pt["act_as"]("carol")
    listed = {c["name"]: c for c in (await http.get("/api/campaigns")).json()["items"]}
    assert listed["spring-cleanup"]["my_projects"] == ["orbit-p"]
    pt["act_as"]("manager1")
    assert (await http.delete(f"/api/projects/orbit-p/campaigns/{campaigns['active']}")).status_code == 204
    assert (await http.delete(f"/api/projects/orbit-p/campaigns/{campaigns['active']}")).status_code == 409


async def test_teams_show_only_own_or_joinable_and_keep_a_lead(pt):
    http = pt["http"]
    pt["act_as"]("carol")
    assert (await http.post("/api/teams", json={"name": "nope"})).status_code == 403
    pt["act_as"]("manager1")
    open_team = (await http.post("/api/teams", json={"name": "navigators"})).json()["id"]
    private = (await http.post("/api/teams", json={"name": "skunkworks", "invite_only": True})).json()["id"]
    assert (await http.post("/api/teams", json={"name": "navigators"})).status_code == 409
    assert (await http.post("/api/projects/closed-p/teams", json={"team_id": open_team})).status_code == 200
    assert (await http.post("/api/projects/orbit-p/teams", json={"team_id": open_team})).status_code == 200

    pt["act_as"]("carol")
    teams = {t["name"]: t for t in (await http.get("/api/teams")).json()["items"]}
    assert set(teams) == {"navigators"}
    # The invite-only project name stays hidden from someone outside it.
    assert teams["navigators"]["projects"] == ["orbit-p"]
    assert (await http.get(f"/api/teams/{private}")).status_code == 404
    assert (await http.post(f"/api/teams/{private}/join")).status_code == 404
    assert (await http.post(f"/api/teams/{open_team}/join")).status_code == 200
    assert (await http.post(f"/api/teams/{open_team}/members", json={"user_id": "dana"})).status_code == 403
    assert (await http.get("/api/teams", params={"mine": True})).json()["total"] == 1

    pt["act_as"]("manager1")
    assert (await http.post(f"/api/teams/{private}/members", json={"user_id": "vera"})).status_code == 200
    assert (await http.post(f"/api/teams/{private}/members", json={"user_id": "ghost"})).status_code == 422
    assert (await http.delete(f"/api/teams/{private}/members/manager1")).status_code == 403
    assert (await http.patch(f"/api/teams/{private}/members/vera", json={"role": "lead"})).status_code == 200
    assert (await http.delete(f"/api/teams/{private}/members/manager1")).status_code == 204
    pt["act_as"]("vera")
    detail = (await http.get(f"/api/teams/{private}")).json()
    assert [(m["user_id"], m["role"]) for m in detail["members_list"]] == [("vera", "lead")]
    assert (await http.post(f"/api/teams/{private}/delete", json={"confirm": "wrong"})).status_code == 422
    assert (await http.post(f"/api/teams/{private}/delete", json={"confirm": "skunkworks"})).status_code == 204
    assert {e.event_type for e in await pt["scalar"](
        select(AuditLog).where(AuditLog.tenant_id == TENANT, AuditLog.scope == "team")
    )} >= {"team.created", "team.member_added", "team.member_role_changed", "team.member_left", "team.deleted"}
    assert await pt["scalar"](select(Team).where(Team.id == uuid.UUID(private))) == []


async def test_other_tenant_projects_and_teams_stay_invisible(pt):
    http = pt["http"]
    pt["act_as"]("owner1")
    assert (await http.patch("/api/projects/foreign-p", json={"description": "x"})).status_code == 404
    assert (await http.post("/api/projects/foreign-p/archive")).status_code == 404
    assert "foreign-p" not in {p["name"] for p in (await http.get("/api/projects")).json()["items"]}
    async with pt["sessions"]() as db:
        team = Team(tenant_id=OTHER, name="elsewhere", created_by="owner1")
        db.add(team)
        await db.commit()
    assert (await http.get(f"/api/teams/{team.id}")).status_code == 404
    assert (await http.post("/api/projects/orbit-p/teams", json={"team_id": str(team.id)})).status_code == 404


async def test_mcp_agents_use_the_same_project_rules(pt):
    """MCP's manage_project acts through project governance: same locks, roles, guards and audit.

    An agent needs memory:admin (the transport's half) and a live owner or
    project-manager membership (Core's half). Every role, viewer included,
    can be granted; only an owner grants ownership; the last manager stays.
    """
    agent = ActorContext.for_agent("deploy-bot", TENANT, ["memory:admin"])
    unscoped = ActorContext.for_agent("deploy-bot", TENANT, ["memory:write"])
    async with pt["sessions"]() as db:
        with pytest.raises(ProjectAccessDeniedError):  # scope alone does not manage a project
            await project_governance.add_member(db, agent, "orbit-p", "mcp-reader", "viewer")
        db.add(ProjectMembership(project_id="orbit-p", user_id="deploy-bot", role="admin", joined_by="seed"))
        await db.commit()
    async with pt["sessions"]() as db:
        with pytest.raises(ProjectAccessDeniedError):  # membership alone does not either
            await project_governance.add_member(db, unscoped, "orbit-p", "mcp-reader", "viewer")
        assert await project_governance.add_member(db, agent, "orbit-p", "mcp-reader", "viewer") is True
        with pytest.raises(ProjectAccessDeniedError):  # a project manager never grants ownership
            await project_governance.add_member(db, agent, "orbit-p", "mcp-heir", "owner")
        await db.commit()
    [reader] = await pt["scalar"](select(ProjectMembership).where(
        ProjectMembership.project_id == "orbit-p", ProjectMembership.user_id == "mcp-reader"))
    assert (reader.role, reader.joined_by) == ("viewer", "deploy-bot")
    [event] = await pt["events"]("project.member_added")
    assert (event.actor_id, event.event_metadata["via"], event.event_metadata["role"]) == (
        "deploy-bot", "mcp", "viewer")

    async with pt["sessions"]() as db:
        created = await project_governance.create_project(db, agent, "comet-p", invite_only=True)
        await db.commit()
    assert created.created_by == "deploy-bot"
    roles = await pt["scalar"](select(ProjectMembership.role).where(ProjectMembership.project_id == "comet-p"))
    assert roles == ["owner"]
    async with pt["sessions"]() as db:
        with pytest.raises(LastOwnerError):  # the creator cannot leave its only-owner project
            await project_governance.remove_member(db, unscoped, "comet-p", "deploy-bot")
    [created_event] = await pt["events"]("project.created")
    assert created_event.event_metadata == {"project_id": "comet-p", "via": "mcp", "invite_only": True}
    async with pt["sessions"]() as db:
        await db.execute(text("delete from project_memberships where project_id = 'comet-p' "
                              "or user_id in ('deploy-bot', 'mcp-reader')"))
        await db.execute(text("delete from projects where name = 'comet-p'"))
        await db.commit()


async def test_campaign_creation_editing_and_tenant_isolation(pt):
    http = pt["http"]
    pt["act_as"]("carol")
    assert (await http.post("/api/campaigns", json={"name": "Beacon"})).status_code == 403

    pt["act_as"]("manager1")
    made = await http.post("/api/campaigns", json={
        "name": "Beacon", "description": "Shared launch", "default_ttl_days": 45,
    })
    assert made.status_code == 201, made.text
    campaign = made.json()
    assert (campaign["name"], campaign["default_ttl_days"], campaign["status"]) == ("Beacon", 45, "active")
    assert (await http.post("/api/campaigns", json={"name": "Beacon"})).status_code == 409
    changed = await http.patch(f"/api/campaigns/{campaign['id']}", json={
        "description": "Launch complete", "status": "completed",
    })
    assert changed.status_code == 200, changed.text
    assert changed.json()["status"] == "completed"
    assert (await http.patch(f"/api/campaigns/{campaign['id']}", json={"description": "again"})).status_code == 409
    foreign = await http.patch(f"/api/campaigns/{pt['campaigns']['foreign']}", json={"description": "hidden"})
    assert foreign.status_code == 404

    created = await pt["events"]("campaign.created")
    updated = await pt["events"]("campaign.updated")
    assert len(created) == len(updated) == 1
    assert updated[0].event_metadata["before"]["status"] == "active"
    assert updated[0].event_metadata["after"]["status"] == "completed"


async def test_campaign_creation_rolls_back_when_audit_fails(pt):
    pt["act_as"]("owner1")
    with patch("memoryhub_core.services.project_governance.stage_event", side_effect=RuntimeError("audit failed")):
        with pytest.raises(RuntimeError, match="audit failed"):
            await pt["http"].post("/api/campaigns", json={"name": "Not persisted"})
    rows = await pt["scalar"](select(Campaign).where(Campaign.tenant_id == TENANT, Campaign.name == "Not persisted"))
    assert rows == []
