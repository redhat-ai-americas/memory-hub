# ruff: noqa: F811 - the shared fixtures are imported from test_admin_privacy_pg
"""Memory browser, timeline and memory page against a real PostgreSQL database.

Core ``services.memory_views`` decides visibility, redaction and the actions
offered; ``services.memory_moderation`` applies quarantine and contradiction
reports. Covers paging with hidden rows selected out in SQL, facet counts
that match their filters, the timeline over the same selection, the version
chain with weight and writer, hidden neighbours, branches and similar
memories, lifecycle states and requests, tenant isolation and rollback when
the audit write fails.

Fixtures from test_admin_privacy_pg.py (project atlas-p: alice and carol
members, bob project admin; ``admin`` moderates atlas-p) and
test_requests_pg.py (projects borealis-p and vault-p, requests cleared).
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from memoryhub_core.authorization.human import Access, Principal
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.contradiction import ContradictionReport
from memoryhub_core.models.memory import MemoryNode, MemoryRelationship
from memoryhub_core.models.project import ProjectMembership
from memoryhub_core.models.schemas import MemoryNodeUpdate
from memoryhub_core.services import memory_views
from memoryhub_core.services import requests as request_service
from memoryhub_core.services.embeddings import MockEmbeddingService
from memoryhub_core.services.exceptions import MemoryNotFoundError
from memoryhub_core.services.memory import delete_memory, get_memory_history, update_memory
from sqlalchemy import delete, select, update

from tests.test_admin_privacy_pg import TENANT, database, env  # noqa: F401 - shared fixtures
from tests.test_requests_pg import req  # noqa: F401 - clears requests between tests

OTHER_TENANT = "tenant-privacy-other"
MODERATOR = dict(human_projects={"atlas-p"}, human_project_admins={"atlas-p"},
                 moderation_scopes={"project", "organizational"})
ADMIN2 = Access(principal=Principal("admin2", "admin", TENANT), **MODERATOR)


async def _rows(env, model, *where):
    async with env["sessions"]() as db:
        stmt = select(model).where(*where)
        if model is AuditLog:
            stmt = stmt.where(AuditLog.tenant_id == TENANT).order_by(AuditLog.id)
        return (await db.execute(stmt)).scalars().all()


async def _set(env, ids, **values):
    async with env["sessions"]() as db:
        await db.execute(update(MemoryNode).where(MemoryNode.id.in_(ids)).values(**values))
        await db.commit()


async def _raw(env, *, content, scope="user", owner="bob", tenant=TENANT, scope_id=None, parent=None,
               branch=None, embedding=None) -> MemoryNode:
    """A row written straight to the table, for shapes the services refuse."""
    async with env["sessions"]() as db:
        node_id = uuid.uuid4()
        node = MemoryNode(
            id=node_id,
            logical_id=node_id,
            content=content,
            stub=content[:40],
            scope=scope,
            scope_id=scope_id,
            owner_id=owner,
            actor_id=owner,
            weight=0.5,
            tenant_id=tenant,
            parent_id=parent,
            branch_type=branch,
            embedding=embedding,
        )
        db.add(node)
        await db.commit()
        return node


async def _membership(env, user, role):
    """Moderation rechecks a live project membership; the fixture admin manages atlas-p."""
    async with env["sessions"]() as db:
        db.add(ProjectMembership(project_id="atlas-p", user_id=user, role=role, joined_by="bob"))
        await db.commit()


@pytest.fixture
async def views(req):
    yield req
    async with req["sessions"]() as db:
        await db.execute(delete(MemoryNode).where(MemoryNode.tenant_id == OTHER_TENANT))
        await db.commit()


async def _browse_all(http, **params):
    first = await http.get("/api/memories/browse", params={"per_page": 2, **params})
    assert first.status_code == 200, first.text
    body = first.json()
    ids = [item["id"] for item in body["items"]]
    for page in range(2, -(-body["total"] // 2) + 1):
        more = await http.get("/api/memories/browse", params={"per_page": 2, "page": page, **params})
        ids += [item["id"] for item in more.json()["items"]]
    return body, ids


async def test_pages_hold_exactly_the_visible_rows_and_the_total_counts_them(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    mine = [await seed(f"Atlas note {n}") for n in range(3)]
    personal = await seed("Alice's own note", scope="user", owner="alice", actor="alice")
    hidden = [await seed("Bob's private note", scope="user", owner="bob", actor="bob"),
              await seed("Quarantined atlas note"), await seed("Deleted atlas note")]
    await _set(views, [hidden[1].id], status="quarantined")
    async with views["sessions"]() as db:
        await delete_memory(hidden[2].id, db, tenant_id=TENANT)
    await _raw(views, content="Other tenant note", scope="organizational", tenant=OTHER_TENANT)

    body, ids = await _browse_all(http)
    expected = {str(n.id) for n in [*mine, personal]}
    assert body["total"] == len(expected) and sorted(ids) == sorted(expected)

    act_as("admin", "admin")
    body, ids = await _browse_all(http, tab="all")
    # A personal row is not an admin's even as metadata (#667).
    assert body["total"] == len(ids) == 4 and str(personal.id) not in ids and str(hidden[0].id) not in ids
    quarantined = await http.get("/api/memories/browse", params={"tab": "quarantined"})
    row = quarantined.json()["items"][0]
    assert (row["id"], row["lifecycle"], row["capabilities"]["unquarantine"]) == (str(hidden[1].id), "quarantined",
                                                                                  True)
    deleted = (await http.get("/api/memories/browse", params={"tab": "deleted"})).json()["items"][0]
    assert (deleted["lifecycle"], deleted["redacted"], deleted["capabilities"]["request_hard_delete"]) == (
        "deleted", True, True)


async def test_the_contradicted_facet_counts_what_its_filter_returns(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    visible = await seed("Atlas guidance")
    redacted = await _raw(views, content="Borealis guidance", scope="project", scope_id="borealis-p", owner="bob")
    async with views["sessions"]() as db:
        for memory in (visible, redacted):
            db.add(ContradictionReport(memory_id=memory.id, observed_behavior="Did otherwise", confidence=0.7,
                                       reporter="carol", tenant_id=TENANT))
        await db.commit()
    act_as("admin", "admin")
    body = (await http.get("/api/memories/browse", params={"tab": "all"})).json()
    filtered = (await http.get("/api/memories/browse", params={"tab": "all", "flag": "contradicted"})).json()
    assert body["facets"]["flags"]["contradicted"] == filtered["total"] == 1
    assert [item["id"] for item in filtered["items"]] == [str(visible.id)]


async def test_the_timeline_counts_the_browser_selection(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    old = await seed("Atlas from last week")
    await seed("Atlas today")
    await seed("Second today")
    await seed("Personal today", scope="user", owner="alice", actor="alice")
    await _set(views, [old.id], created_at=datetime.now(UTC) - timedelta(days=7))
    await _raw(views, content="Bob's private note")

    timeline = await http.get("/api/memories/timeline")
    assert timeline.status_code == 200, timeline.text
    body = timeline.json()
    browse = (await http.get("/api/memories/browse")).json()
    assert body["total"] == browse["total"] == 4 and len(body["buckets"]) == 2
    assert [bucket["count"] for bucket in body["buckets"]] == [1, 3]
    weekly = (await http.get("/api/memories/timeline", params={"bucket": "week", "scope": "user"})).json()
    assert weekly["total"] == 1
    today = datetime.now(UTC).date().isoformat()
    assert (await http.get("/api/memories/timeline", params={"from": today})).json()["total"] == 3

    act_as("admin", "admin")
    admin = (await http.get("/api/memories/timeline")).json()
    assert admin["total"] == 3  # the personal rows are not counted for an admin (#667)
    assert (await http.get("/api/memories/timeline", params={"actor": "alice"})).status_code == 403
    assert (await http.get("/api/memories/timeline", params={"bucket": "year"})).status_code == 422


async def test_timeline_points_share_browser_visibility_and_redaction(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    visible = await seed("Visible Atlas memory")
    private = await seed("Alice's private memory", scope="user", owner="alice", actor="alice")
    await _raw(views, content="Bob's private memory")
    hidden_content = await _raw(
        views, content="Borealis project secret", scope="project", scope_id="borealis-p", owner="bob",
    )

    user = await http.get("/api/memories/timeline/points", params={"scope": "project"})
    assert user.status_code == 200, user.text
    assert {item["id"] for item in user.json()["items"]} == {str(visible.id)}
    assert user.json()["total"] == 1

    # URL query values are strings; all supported UI period choices must parse
    # to integers before the shared Core timeline query validates them.
    for days in (0, 7, 30, 90, 365):
        response = await http.get("/api/memories/timeline/points", params={"days": days})
        assert response.status_code == 200, response.text
    invalid_period = await http.get("/api/memories/timeline/points", params={"days": 1})
    assert invalid_period.status_code == 422

    act_as("admin", "admin")
    admin = await http.get("/api/memories/timeline/points", params={"tab": "all"})
    assert admin.status_code == 200, admin.text
    items = {item["id"]: item for item in admin.json()["items"]}
    assert str(private.id) not in items
    assert str(hidden_content.id) in items
    assert items[str(hidden_content.id)]["redacted"] is True
    assert items[str(hidden_content.id)]["stub"] == "Content hidden"
    assert items[str(hidden_content.id)]["owner_id"] is None
    assert items[str(hidden_content.id)]["domains"] == []
    assert admin.json()["total"] == len(items)
    assert (await http.get("/api/memories/timeline/points", params={"actor": "alice"})).status_code == 403
    assert (await http.get("/api/memories/timeline/points", params={"max_items": 1501})).status_code == 422


async def test_semantic_browser_ranks_vectors_and_reuses_the_visible_selection_for_timeline_and_export(views):
    http, seed = views["http"], views["seed"]
    matching = await seed("gripper torque calibration")
    other = await seed("garden flowers")
    await _raw(views, content="gripper torque secret", owner="bob",
               embedding=await MockEmbeddingService().embed("gripper torque"))
    response = await http.get("/api/memories/browse", params={"q": "gripper torque", "mode": "semantic"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["search_mode"] == "semantic"
    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == [str(matching.id), str(other.id)]
    assert body["items"][0]["score"] > body["items"][1]["score"]
    timeline = (await http.get("/api/memories/timeline", params={"q": "gripper torque", "mode": "semantic"})).json()
    assert timeline["total"] == body["total"]
    exported = await http.get("/api/memories/export", params={"q": "gripper torque", "mode": "semantic"})
    assert {json.loads(line)["id"] for line in exported.text.splitlines()} == {str(matching.id), str(other.id)}


async def test_browser_near_duplicate_scores_exclude_hidden_candidates(views):
    http, seed = views["http"], views["seed"]
    first = await seed("calibration torque limit")
    second = await seed("calibration torque limit")
    hidden = await _raw(views, content="private exact match", owner="bob",
                        embedding=await MockEmbeddingService().embed("calibration torque limit"))
    response = await http.get("/api/memories/browse")
    assert response.status_code == 200, response.text
    items = {item["id"]: item for item in response.json()["items"]}
    assert items[str(first.id)]["near_duplicate"] >= 0.8
    assert items[str(second.id)]["near_duplicate"] >= 0.8
    assert str(hidden.id) not in items


async def test_versions_carry_weight_and_writer_and_hide_writers_from_admins(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    first = await seed("Torque limit 11 Nm", weight=0.6)
    second = await views["new_version"](first.id, "Torque limit 12 Nm")

    detail = (await http.get(f"/api/memory/{first.id}/context")).json()
    assert [(v["version"], v["actor_id"], v["weight"]) for v in detail["versions"]] == [
        (2, "alice", 0.6), (1, "alice-agent", 0.6)]
    paged = (await http.get(f"/api/memory/{second.id}/versions", params={"limit": 1, "offset": 1})).json()
    assert ([v["version"] for v in paged["versions"]], paged["total_versions"], paged["has_more"]) == ([1], 2, False)
    legacy = (await http.get(f"/api/memory/{first.id}/history")).json()
    assert [v["version"] for v in legacy] == [2, 1]

    async with views["sessions"]() as db:  # MCP read_memory embeds the same version fields
        history = await get_memory_history(first.id, db, tenant_id=TENANT)
    assert [(v.version, v.actor_id, v.weight) for v in history["versions"]] == [(2, "alice", 0.6),
                                                                              (1, "alice-agent", 0.6)]

    act_as("admin", "admin")
    admin = (await http.get(f"/api/memory/{first.id}/context")).json()
    assert {v["actor_id"] for v in admin["versions"]} == {None} and admin["memory"]["owner_id"] is None
    assert "alice" not in str(admin)


async def test_a_memory_page_never_shows_a_hidden_version_neighbour_branch_or_match(views):
    http, seed = views["http"], views["seed"]
    note = await seed("Shared gripper settings")
    secret = await _raw(views, content="Bob's private gripper notes")
    rival = await _raw(views, content="Bob's private branch", parent=note.id, branch="rationale")
    shared = await seed("Measured on rig 4", parent=note.id, branch="rationale")
    other = await seed("Calibration log")
    async with views["sessions"]() as db:
        for target in (secret.id, other.id):
            db.add(MemoryRelationship(source_id=note.id, target_id=target, relationship_type="related_to",
                                      created_by="bob", tenant_id=TENANT))
        stored = (await db.execute(select(MemoryNode.embedding).where(MemoryNode.id == note.id))).scalar_one()
        await db.execute(update(MemoryNode).where(MemoryNode.id.in_([secret.id, other.id]))
                         .values(embedding=stored))
        await db.commit()

    response = await http.get(f"/api/memory/{note.id}/context")
    assert response.status_code == 200, response.text
    body = response.json()
    assert [rel["other"]["id"] for rel in body["relationships"]] == [str(other.id)]
    assert body["relationships_omitted"] == 0
    assert [branch["id"] for branch in body["branches"]] == [str(shared.id)]
    assert [match["id"] for match in body["similar"]] == [str(other.id)]
    assert "private" not in response.text and str(rival.id) not in response.text
    assert (await http.get(f"/api/memory/{secret.id}/context")).status_code == 404


async def test_who_may_open_a_removed_memory_and_ask_for_it_back(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    gone = await seed("Removed by mistake")
    personal = await seed("Personal and removed", scope="user", owner="alice", actor="alice")
    async with views["sessions"]() as db:
        await delete_memory(gone.id, db, tenant_id=TENANT)
        await delete_memory(personal.id, db, tenant_id=TENANT)

    page = (await http.get(f"/api/memory/{gone.id}/context")).json()
    memory = page["memory"]
    assert (memory["lifecycle"], memory["redacted"], memory["content"]) == ("deleted", True, "")
    assert memory["capabilities"]["request_restore"] is True and memory["capabilities"]["write"] is False
    # Moderators never review personal memories (#667): there is nothing to ask.
    assert (await http.get(f"/api/memory/{personal.id}/context")).status_code == 404

    async with views["sessions"]() as db:
        await request_service.create_request(db, Access(principal=Principal("alice", "user", TENANT),
                                                        agents={"alice-agent"}, human_projects={"atlas-p"}),
                                             kind="restore", memory_id=gone.id)
        await db.commit()
    memory = (await http.get(f"/api/memory/{gone.id}/context")).json()["memory"]
    assert memory["capabilities"]["request_restore"] is False
    assert memory["pending_requests"] == [{"kind": "restore", "mine": True}]

    act_as("carol")  # a project member, but not the author
    assert (await http.get(f"/api/memory/{gone.id}/context")).status_code == 404
    act_as("admin", "admin")
    memory = (await http.get(f"/api/memory/{gone.id}/context")).json()["memory"]
    assert memory["pending_requests"] == [{"kind": "restore", "mine": False}]  # never who asked
    assert memory["capabilities"]["request_hard_delete"] is True


async def test_an_open_hard_delete_request_is_shown_to_the_other_moderator(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    leak = await seed("Leaked credential")
    async with views["sessions"]() as db:
        await request_service.create_hard_delete_request(db, ADMIN2, leak.id, reason="Credential leak")
        await db.commit()
    act_as("admin", "admin")
    memory = (await http.get(f"/api/memory/{leak.id}/context")).json()["memory"]
    assert memory["pending_requests"] == [{"kind": "hard_delete", "mine": False}]
    assert memory["capabilities"]["request_hard_delete"] is False
    assert memory["capabilities"]["quarantine"] is True
    act_as("alice")
    memory = (await http.get(f"/api/memory/{leak.id}/context")).json()["memory"]
    assert memory["pending_requests"] == [] and memory["capabilities"]["request_hard_delete"] is False


async def test_another_tenants_memory_is_never_found(views):
    http, act_as = views["http"], views["act_as"]
    foreign = await _raw(views, content="Other tenant policy", scope="organizational", tenant=OTHER_TENANT)
    for name, role in (("alice", "user"), ("admin", "admin")):
        act_as(name, role)
        for path in ("context", "versions", "history"):
            assert (await http.get(f"/api/memory/{foreign.id}/{path}")).status_code == 404
        browse = (await http.get("/api/memories/browse", params={"tab": "all"} if role == "admin" else {})).json()
        assert str(foreign.id) not in str(browse)
    async with views["sessions"]() as db:
        with pytest.raises(MemoryNotFoundError):
            await memory_views.memory_detail(db, Access(principal=Principal("bob", "user", OTHER_TENANT)),
                                             uuid.uuid4())


async def test_source_uses_the_detail_visibility_and_only_recorded_references(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    note = await seed("Atlas sourced guidance")
    await _set(views, [note.id], metadata_={
        "document_id": "doc-17", "extraction_source": {"thread_id": "thread-9"},
    })
    branch = await _raw(views, content="Recorded provenance", scope="project", scope_id="atlas-p",
                        owner="alice", parent=note.id, branch="provenance")

    act_as("alice")
    response = await http.get(f"/api/memory/{note.id}/source")
    assert response.status_code == 200, response.text
    source = response.json()
    assert source["document_id"] == "doc-17" and source["conversation_id"] == "thread-9"
    assert source["provenance"] == [{"id": str(branch.id), "content": "Recorded provenance",
                                     "created_at": source["provenance"][0]["created_at"]}]
    assert source["extraction_run_id"] is None

    act_as("admin", "admin")
    assert (await http.get(f"/api/memory/{note.id}/source")).json()["document_id"] == "doc-17"
    await _set(views, [note.id], status="soft_deleted", deleted_at=datetime.now(UTC))
    hidden = (await http.get(f"/api/memory/{note.id}/source")).json()
    assert hidden["document_id"] is None and hidden["conversation_id"] is None
    assert hidden["actor_id"] is None and hidden["provenance"] == []

    personal = await _raw(views, content="Alice's personal origin", scope="user", owner="alice")
    await _set(views, [personal.id], metadata_={"document_id": "private-document"})
    assert (await http.get(f"/api/memory/{personal.id}/source")).status_code == 404

    foreign = await _raw(views, content="Other tenant source", scope="organizational", tenant=OTHER_TENANT)
    assert (await http.get(f"/api/memory/{foreign.id}/source")).status_code == 404


async def test_quarantine_and_release_are_audited_and_preflighted(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    first, second = await seed("Suspicious note"), await seed("Another note")
    foreign = await _raw(views, content="Borealis note", scope="project", scope_id="borealis-p", owner="bob")
    await _membership(views, "admin", "admin")
    act_as("admin", "admin")
    # One memory the admin does not moderate fails the whole set.
    refused = await http.post("/api/memories/bulk", json={"action": "quarantine",
                                                          "ids": [str(first.id), str(foreign.id)]})
    assert refused.status_code == 404
    assert {n.status for n in await _rows(views, MemoryNode, MemoryNode.id.in_([first.id, foreign.id]))} == {"active"}
    done = await http.post("/api/memories/bulk", json={"action": "quarantine", "reason": "Review",
                                                       "ids": [str(first.id), str(second.id)]})
    assert done.status_code == 200, done.text
    assert (await http.post("/api/memories/bulk", json={"action": "quarantine",
                                                        "ids": [str(first.id)]})).status_code == 409
    events = await _rows(views, AuditLog, AuditLog.event_type == "admin.quarantine")
    assert sorted(e.memory_id for e in events) == sorted([first.id, second.id])
    assert {e.event_metadata["reason"] for e in events} == {"Review"}
    released = await http.post("/api/memories/bulk", json={"action": "restore", "ids": [str(first.id)]})
    assert released.status_code == 200
    assert (await _rows(views, MemoryNode, MemoryNode.id == first.id))[0].status == "active"
    act_as("alice")
    assert (await http.post("/api/memories/bulk", json={"action": "quarantine",
                                                        "ids": [str(second.id)]})).status_code == 403


async def _ok(call) -> bool:
    """Whether a request succeeded; a failed commit surfaces as an error or a 500."""
    try:
        return (await call).status_code < 400
    except Exception:  # noqa: BLE001 - the database rejected the audit row
        return False


def _broken_audit(session, *, actor_id, tenant_id, event_type, scope, owner_id, memory_id=None, metadata=None):
    # event_type is NOT NULL: the audit row fails at commit, as a real audit failure would.
    session.add(AuditLog(event_type=None, actor_id=actor_id, driver_id=actor_id, scope=scope, owner_id=owner_id,
                         memory_id=memory_id, decision="allowed", tenant_id=tenant_id))


async def test_a_failed_audit_write_rolls_back_quarantine_and_reports(views, monkeypatch):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    note = await seed("Audited note")
    monkeypatch.setattr("memoryhub_core.services.memory_moderation.stage_event", _broken_audit)
    act_as("admin", "admin")
    await _membership(views, "admin", "admin")
    assert not await _ok(http.post("/api/memories/bulk", json={"action": "quarantine", "ids": [str(note.id)]}))
    assert (await _rows(views, MemoryNode, MemoryNode.id == note.id))[0].status == "active"
    act_as("carol")
    assert not await _ok(http.post(f"/api/memory/{note.id}/contradictions",
                                   json={"observed_behavior": "Did otherwise", "confidence": 0.6}))
    assert await _rows(views, ContradictionReport, ContradictionReport.memory_id == note.id) == []


async def test_a_contradiction_is_reported_by_someone_who_may_change_the_memory(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    note = await seed("Use torque 11 Nm")
    act_as("dana")  # not a project member: the memory is not revealed
    report = {"observed_behavior": "Used 12 Nm", "confidence": 0.7}
    assert (await http.post(f"/api/memory/{note.id}/contradictions", json=report)).status_code == 404
    act_as("carol")
    reported = await http.post(f"/api/memory/{note.id}/contradictions", json=report)
    assert reported.status_code == 201 and reported.json() == {"unresolved": 1}
    event = (await _rows(views, AuditLog, AuditLog.event_type == "memory.contradiction_reported"))[0]
    assert (event.actor_id, event.memory_id) == ("carol", note.id)
    page = (await http.get(f"/api/memory/{note.id}/context")).json()
    assert [c["observed_behavior"] for c in page["contradictions"]] == ["Used 12 Nm"]
    assert page["memory"]["capabilities"]["report_contradiction"] is True


async def test_bulk_weight_versions_visible_items_and_reports_hidden_items(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    note = await seed("A project observation")
    hidden = await _raw(views, content="Other tenant observation", scope="project",
                        scope_id="atlas-p", owner="alice", tenant=OTHER_TENANT)
    act_as("carol")
    response = await http.post("/api/memories/bulk", json={
        "action": "weight", "ids": [str(note.id), str(hidden.id)], "weight": 0.2,
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["done"]) == 1 and body["done"][0]["id"] == str(note.id)
    assert body["errors"] == [{"id": str(hidden.id), "code": "not_found"}]
    versions = await _rows(views, MemoryNode, MemoryNode.logical_id == note.logical_id)
    assert sorted((v.version, v.weight, v.is_current) for v in versions) == [
        (1, note.weight, False), (2, 0.2, True),
    ]
    event = (await _rows(views, AuditLog, AuditLog.event_type == "memory.update"))[-1]
    assert event.memory_id == note.id and event.event_metadata == {"bulk": True, "weight": 0.2}


async def test_bulk_weight_rolls_back_versions_when_audit_fails(views, monkeypatch):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    note = await seed("A weight change")
    act_as("carol")
    monkeypatch.setattr("memoryhub_core.services.memory_moderation.stage_event", _broken_audit)
    assert not await _ok(http.post("/api/memories/bulk", json={
        "action": "weight", "ids": [str(note.id)], "weight": 0.2,
    }))
    versions = await _rows(views, MemoryNode, MemoryNode.logical_id == note.logical_id)
    assert [(v.version, v.is_current) for v in versions] == [(1, True)]


async def test_weight_version_without_commit_rolls_back_and_session_can_be_reused(views):
    note = await views["seed"]("Original weight")
    async with views["sessions"]() as db:
        await update_memory(note.id, MemoryNodeUpdate(weight=0.2), db,
                            MockEmbeddingService(), commit=False)
        in_transaction = (await db.execute(select(MemoryNode).where(
            MemoryNode.logical_id == note.logical_id))).scalars().all()
        assert len(in_transaction) == 2
        await db.rollback()
        after = (await db.execute(select(MemoryNode).where(
            MemoryNode.logical_id == note.logical_id))).scalars().all()
        assert len(after) == 1 and after[0].is_current is True
        await update_memory(note.id, MemoryNodeUpdate(weight=0.3), db,
                            MockEmbeddingService(), commit=False)
        await db.commit()
    final = await _rows(views, MemoryNode, MemoryNode.logical_id == note.logical_id)
    assert sorted((row.version, row.weight) for row in final) == [(1, note.weight), (2, 0.3)]


async def test_bulk_delete_reports_each_hidden_item_without_blocking_visible_deletes(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    note = await seed("Remove this project note")
    hidden = await _raw(views, content="Other tenant note", scope="project",
                        scope_id="atlas-p", owner="alice", tenant=OTHER_TENANT)
    act_as("alice")
    result = await http.post("/api/memories/bulk", json={
        "action": "delete", "ids": [str(note.id), str(hidden.id)],
    })
    assert result.status_code == 200, result.text
    assert result.json() == {"done": [str(note.id)],
                             "errors": [{"id": str(hidden.id), "code": "not_found"}]}
    assert (await _rows(views, MemoryNode, MemoryNode.id == note.id))[0].deleted_at is not None
    assert (await _rows(views, MemoryNode, MemoryNode.id == hidden.id))[0].deleted_at is None


async def test_bulk_delete_rolls_back_when_audit_insert_fails(views, monkeypatch):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    note = await seed("Keep if audit fails")
    act_as("alice")
    monkeypatch.setattr("memoryhub_core.services.memory_moderation.stage_event", _broken_audit)
    assert not await _ok(http.post("/api/memories/bulk", json={
        "action": "delete", "ids": [str(note.id)],
    }))
    assert (await _rows(views, MemoryNode, MemoryNode.id == note.id))[0].deleted_at is None


async def test_redacted_memory_detail_hides_source(views):
    http, act_as, seed = views["http"], views["act_as"], views["seed"]
    note = await seed("Sensitive project note")
    await _set(views, [note.id], source="import")
    async with views["sessions"]() as db:
        await delete_memory(note.id, db, tenant_id=TENANT)
    act_as("admin", "admin")
    result = await http.get(f"/api/memory/{note.id}/context")
    assert result.status_code == 200, result.text
    assert result.json()["memory"]["redacted"] is True
    assert result.json()["memory"]["source"] is None
