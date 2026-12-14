# ruff: noqa: F811 - the shared fixtures are imported from test_admin_privacy_pg
"""Memory lifecycle (restore from deletion, hard delete) against a real PostgreSQL database.

Both changes are exercised through the review queue, as reviewers use them:
one decision, one transaction. Covers restoring exactly what one soft delete
removed, removing a whole closure while the request keeps its history,
rollback when the audit write fails, two moderators deciding at once, the
tenant and moderation checks, and that personal memories are never changed
through review.

Fixtures from test_admin_privacy_pg.py (project atlas-p: alice and carol
members, bob project admin; ``admin`` moderates atlas-p).
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from memoryhub_core.authorization.human import Access, Principal
from memoryhub_core.exceptions import (
    MemoryAccessDeniedError,
    MemoryNotFoundError,
    RequestNotFoundError,
    RequestNotOpenError,
)
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.contradiction import ContradictionReport
from memoryhub_core.models.memory import MemoryNode, MemoryRelationship
from memoryhub_core.models.reconciliation import ReconciliationDecision
from memoryhub_core.models.requests import ReviewRequest
from memoryhub_core.queries import review_queue as queue_queries
from memoryhub_core.services import lifecycle, review_queue
from memoryhub_core.services import requests as request_service
from memoryhub_core.services.admin import hard_delete_memory
from memoryhub_core.services.memory import delete_memory
from sqlalchemy import select, update

from tests.test_admin_privacy_pg import TENANT, database, env  # noqa: F401 - shared fixtures
from tests.test_requests_pg import req  # noqa: F401 - clears requests between tests

REPO = Path(__file__).resolve().parents[3]
ALICE = Access(principal=Principal("alice", "user", TENANT), agents={"alice-agent"}, human_projects={"atlas-p"})
BOB = Access(principal=Principal("bob", "user", TENANT), human_projects={"atlas-p"},
             human_project_admins={"atlas-p"})
MODERATOR = dict(human_projects={"atlas-p"}, human_project_admins={"atlas-p"},
                 moderation_scopes={"project", "organizational"})
ADMIN = Access(principal=Principal("admin", "admin", TENANT), **MODERATOR)
ADMIN2 = Access(principal=Principal("admin2", "admin", TENANT), **MODERATOR)
ADMIN3 = Access(principal=Principal("admin3", "admin", TENANT), **MODERATOR)


async def _rows(env, model, *where):
    async with env["sessions"]() as db:
        stmt = select(model).where(*where)
        if model is AuditLog:
            stmt = stmt.where(AuditLog.tenant_id == TENANT).order_by(AuditLog.id)
        return (await db.execute(stmt)).scalars().all()


async def _node(env, memory_id) -> MemoryNode | None:
    rows = await _rows(env, MemoryNode, MemoryNode.id == memory_id)
    return rows[0] if rows else None


async def _restore_request(env, memory_id) -> uuid.UUID:
    async with env["sessions"]() as db:
        request = await request_service.create_request(db, ALICE, kind="restore", memory_id=memory_id)
        await db.commit()
        return request.id


async def _hard_delete_request(env, memory_id, by=ADMIN) -> uuid.UUID:
    async with env["sessions"]() as db:
        request = await request_service.create_hard_delete_request(db, by, memory_id, reason="Credential leak")
        await db.commit()
        return request.id


async def _decide(env, access, request_id, *, approve=True):
    async with env["sessions"]() as db:
        decided = await review_queue.decide(db, access, request_id, approve=approve, reason="Reviewed")
        await db.commit()
        return decided


def _broken_audit(session, *, actor_id, tenant_id, event_type, scope, owner_id, memory_id=None, metadata=None):
    # event_type is NOT NULL: the audit row fails at commit, as a real audit failure would.
    session.add(AuditLog(event_type=None, actor_id=actor_id, driver_id=actor_id, scope=scope, owner_id=owner_id,
                         memory_id=memory_id, decision="allowed", tenant_id=tenant_id))


async def test_restore_brings_back_exactly_what_one_delete_removed(req):
    http, act_as = req["http"], req["act_as"]
    first = await req["seed"]("Gripper limit is 11 Nm")
    second = await req["new_version"](first.id, "Gripper limit is 11.5 Nm")
    why = await req["seed"]("Measured on rig 4", parent=second.id, branch="rationale")
    stale = await req["seed"]("Superseded note", parent=second.id, branch="description")
    async with req["sessions"]() as db:
        await delete_memory(stale.id, db, tenant_id=TENANT)  # removed earlier, on its own
    async with req["sessions"]() as db:
        await delete_memory(second.id, db, tenant_id=TENANT)
    request_id = await _restore_request(req, second.id)

    act_as("admin", "admin")
    decided = await http.post(f"/api/review/{request_id}/decision", json={"decision": "approve", "comment": "Reviewed"})
    assert decided.status_code == 200 and decided.json()["outcome"] == "approved", decided.text
    rows = {n.id: n for n in await _rows(req, MemoryNode, MemoryNode.id.in_([first.id, second.id, why.id, stale.id]))}
    assert (rows[second.id].deleted_at, rows[second.id].is_current) == (None, True)
    assert (rows[first.id].deleted_at, rows[first.id].is_current) == (None, False)
    assert (rows[why.id].deleted_at, rows[why.id].is_current) == (None, True)
    assert rows[stale.id].deleted_at is not None  # deleted before, by another delete
    restored = (await _rows(req, AuditLog, AuditLog.event_type == "memory.restored"))[0]
    assert (restored.actor_id, restored.memory_id, restored.event_metadata["restored"]) == ("admin", second.id, 3)
    decided_event = (await _rows(req, AuditLog, AuditLog.event_type == "request.decided"))[0]
    assert decided_event.event_metadata["restored_from"] == "deleted"
    act_as("alice")
    assert (await http.get(f"/api/memory/{second.id}/context")).status_code == 200


async def test_restore_does_not_make_a_branch_from_an_older_root_current(req):
    first = await req["seed"]("Root version one")
    old_branch = await req["seed"]("Evidence attached to version one", parent=first.id, branch="evidence")
    second = await req["new_version"](first.id, "Root version two")
    current_branch = (await _rows(req, MemoryNode, MemoryNode.parent_id == second.id))[0]
    async with req["sessions"]() as db:
        await delete_memory(second.id, db, tenant_id=TENANT)

    request_id = await _restore_request(req, second.id)
    http, act_as = req["http"], req["act_as"]
    act_as("admin", "admin")
    response = await http.post(f"/api/review/{request_id}/decision", json={
        "decision": "approve", "comment": "Restore the latest version",
    })
    assert response.status_code == 200, response.text
    rows = {row.id: row for row in await _rows(req, MemoryNode, MemoryNode.id.in_([first.id, second.id,
                                                                                   old_branch.id,
                                                                                   current_branch.id]))}
    assert rows[second.id].is_current
    assert rows[current_branch.id].is_current
    assert not rows[first.id].is_current
    assert not rows[old_branch.id].is_current


async def test_restore_of_a_branch_selects_its_latest_version(req):
    parent = await req["seed"]("Root memory")
    first = await req["seed"]("Evidence version one", parent=parent.id, branch="evidence")
    second = await req["new_version"](first.id, "Evidence version two")
    async with req["sessions"]() as db:
        await delete_memory(second.id, db, tenant_id=TENANT)

    request_id = await _restore_request(req, second.id)
    await _decide(req, ADMIN, request_id)
    nodes = {node.id: node for node in await _rows(req, MemoryNode, MemoryNode.id.in_([first.id, second.id]))}
    assert not nodes[first.id].is_current and nodes[second.id].is_current


async def test_hard_delete_removes_the_whole_memory_and_keeps_the_request_history(req):
    first = await req["seed"]("Leaked credential v1")
    second = await req["new_version"](first.id, "Leaked credential v2")
    branch = await req["seed"]("Where it was found", parent=second.id, branch="provenance")
    other = await req["seed"]("Unrelated note")
    async with req["sessions"]() as db:
        db.add(MemoryRelationship(source_id=other.id, target_id=second.id, relationship_type="related_to",
                                  created_by="alice", tenant_id=TENANT))
        db.add(ContradictionReport(memory_id=second.id, observed_behavior="Rotated", confidence=0.9,
                                   reporter="carol", tenant_id=TENANT))
        await db.commit()
    # Asked for on the older version: the newer one goes too.
    request_id = await _hard_delete_request(req, first.id)
    with pytest.raises(RequestNotFoundError):  # the moderator who asked cannot decide
        await _decide(req, ADMIN, request_id)
    await _decide(req, ADMIN2, request_id)

    assert await _rows(req, MemoryNode, MemoryNode.id.in_([first.id, second.id, branch.id])) == []
    assert await _node(req, other.id) is not None
    assert await _rows(req, MemoryRelationship, MemoryRelationship.target_id == second.id) == []
    assert await _rows(req, ContradictionReport, ContradictionReport.memory_id == second.id) == []
    request = (await _rows(req, ReviewRequest, ReviewRequest.id == request_id))[0]
    assert (request.state, request.outcome, request.memory_id, request.memory_scope) == (
        "decided", "approved", None, "project")
    async with req["sessions"]() as db:
        history = await queue_queries.history(db, request)
    assert [(e.event_type, e.actor_id) for e in history] == [("request.created", "admin"),
                                                            ("request.decided", "admin2")]
    removed = (await _rows(req, AuditLog, AuditLog.event_type == "memory.hard_deleted"))[0]
    assert (removed.actor_id, removed.memory_id, removed.event_metadata["removed"]) == ("admin2", first.id, 3)
    assert "Leaked" not in str(removed.event_metadata) and len(removed.event_metadata["content_sha256"]) == 64


@pytest.mark.parametrize("change", ["restore", "hard_delete"])
async def test_a_failed_audit_write_rolls_back_the_change_and_the_decision(req, monkeypatch, change):
    note = await req["seed"]("Atlas deploys on Fridays")
    if change == "restore":
        async with req["sessions"]() as db:
            await delete_memory(note.id, db, tenant_id=TENANT)
        request_id = await _restore_request(req, note.id)
    else:
        request_id = await _hard_delete_request(req, note.id)
    monkeypatch.setattr(lifecycle, "stage_event", _broken_audit)
    async with req["sessions"]() as db:
        with pytest.raises(Exception):  # noqa: B017 - the NOT NULL violation of the audit row
            await review_queue.decide(db, ADMIN2, request_id, approve=True, reason="Reviewed")
            await db.commit()
        await db.rollback()
    node = await _node(req, note.id)
    assert node is not None
    assert (node.deleted_at is not None) == (change == "restore")
    assert [r.state for r in await _rows(req, ReviewRequest, ReviewRequest.id == request_id)] == ["open"]
    assert await _rows(req, AuditLog, AuditLog.event_type.in_(["request.decided", "memory.restored",
                                                                "memory.hard_deleted"])) == []


async def test_two_moderators_deciding_a_hard_delete_at_once_remove_it_once(req):
    note = await req["seed"]("Leaked credential")
    request_id = await _hard_delete_request(req, note.id)
    first_locked = asyncio.Event()

    async def decide(reviewer, *, hold):
        async with req["sessions"]() as db:
            try:
                await review_queue.decide(db, reviewer, request_id, approve=True, reason="Reviewed")
                if hold:
                    first_locked.set()
                    await asyncio.sleep(0.3)  # keep the locks while the other moderator waits
                await db.commit()
                return "decided"
            except RequestNotOpenError:
                await db.rollback()
                return "refused"

    async def second():
        await first_locked.wait()
        return await decide(ADMIN3, hold=False)

    assert sorted(await asyncio.gather(decide(ADMIN2, hold=True), second())) == ["decided", "refused"]
    assert await _node(req, note.id) is None
    assert len(await _rows(req, AuditLog, AuditLog.event_type == "memory.hard_deleted")) == 1


async def test_personal_memories_are_never_changed_through_review(req):
    personal = await req["seed"]("Alice prefers metric units", scope="user", owner="alice", actor="alice")
    async with req["sessions"]() as db:
        with pytest.raises(MemoryNotFoundError):  # a moderator cannot even ask
            await request_service.create_hard_delete_request(db, ADMIN, personal.id, reason="x")
        with pytest.raises(MemoryAccessDeniedError):
            await lifecycle.hard_delete(db, memory_id=personal.id, tenant_id=TENANT, actor_id="admin", reason="x",
                                        access=ADMIN)
        with pytest.raises(MemoryAccessDeniedError):
            await lifecycle.hard_delete(db, memory_id=personal.id, tenant_id=TENANT, actor_id="admin", reason="x")
        await db.rollback()
    async with req["sessions"]() as db:
        await delete_memory(personal.id, db, tenant_id=TENANT)
    async with req["sessions"]() as db:
        with pytest.raises(MemoryAccessDeniedError):
            await lifecycle.restore_deleted(db, memory_id=personal.id, tenant_id=TENANT, actor_id="admin")
        await db.rollback()
    assert (await _node(req, personal.id)).deleted_at is not None
    # The operator's incident path (MCP admin_memory) still removes it, through the same removal.
    async with req["sessions"]() as db:
        result = await hard_delete_memory(db, memory_id=personal.id, tenant_id=TENANT, actor_id="ops",
                                          reason="Data spill")
    assert result["versions_deleted"] == 1 and await _node(req, personal.id) is None


async def test_tenant_and_moderation_checks(req):
    note = await req["seed"]("Atlas deploys on Fridays")
    async with req["sessions"]() as db:
        await delete_memory(note.id, db, tenant_id=TENANT)
    async with req["sessions"]() as db:
        with pytest.raises(MemoryNotFoundError):
            await lifecycle.restore_deleted(db, memory_id=note.id, tenant_id="another-tenant", actor_id="admin")
        with pytest.raises(MemoryAccessDeniedError):  # a project admin who is not a moderator
            await lifecycle.restore_deleted(db, memory_id=note.id, tenant_id=TENANT, actor_id="bob", access=BOB)
        with pytest.raises(MemoryNotFoundError):
            await lifecycle.hard_delete(db, memory_id=note.id, tenant_id="another-tenant", actor_id="admin",
                                        reason="x")
        await db.rollback()
    assert (await _node(req, note.id)).deleted_at is not None


async def test_soft_delete_keeps_s3_content_available_for_restore(req):
    note = await req["seed"]("Stored outside the database")
    ref = f"{TENANT}/{note.id}/{note.id}"

    class Storage:
        def __init__(self):
            self.deleted = []

        async def delete_contents(self, refs):
            self.deleted.extend(refs)

    storage = Storage()
    async with req["sessions"]() as db:
        await db.execute(update(MemoryNode).where(MemoryNode.id == note.id).values(
            storage_type="s3", content_ref=ref,
        ))
        await db.commit()
    async with req["sessions"]() as db:
        await delete_memory(note.id, db, storage, tenant_id=TENANT)
    assert storage.deleted == []

    request_id = await _restore_request(req, note.id)
    await _decide(req, ADMIN, request_id)
    restored = await _node(req, note.id)
    assert restored.deleted_at is None and restored.content_ref == ref and restored.storage_type == "s3"


async def test_operator_hard_delete_uses_shared_s3_cleanup_and_hashes_full_content(req, monkeypatch, caplog):
    note = await req["seed"]("Truncated display prefix")
    ref = f"{TENANT}/{note.id}/{note.id}"
    full_content = "Full object content that is longer than the database prefix"

    class Storage:
        def __init__(self):
            self.deleted = []

        async def get_content(self, content_ref):
            assert content_ref == ref
            return full_content

        async def delete_contents(self, content_refs):
            assert await _node(req, note.id) is None  # S3 cleanup follows the DB commit.
            self.deleted.extend(content_refs)

    storage = Storage()
    monkeypatch.setattr(lifecycle, "get_s3_storage_adapter", lambda: storage)
    async with req["sessions"]() as db:
        await db.execute(update(MemoryNode).where(MemoryNode.id == note.id).values(
            content="Truncated display prefix", storage_type="s3", content_ref=ref,
        ))
        db.add(ReconciliationDecision(
            extraction_run_id="run-hard-delete", candidate_content="sensitive candidate text",
            candidate_stub="sensitive candidate", action="create", memory_id=note.id,
            nearest_match_id=note.id, owner_id="alice", tenant_id=TENANT, scope="project", scope_id="atlas-p",
        ))
        await db.commit()

    caplog.set_level("INFO", logger="memoryhub.audit")
    async with req["sessions"]() as db:
        await hard_delete_memory(db, memory_id=note.id, tenant_id=TENANT, actor_id="ops", reason="Data spill",
                                 sanitized_audit=True)
    assert storage.deleted == [ref]
    assert not await _rows(req, ReconciliationDecision, ReconciliationDecision.extraction_run_id ==
                           "run-hard-delete")
    expected = hashlib.sha256(full_content.encode()).hexdigest()
    audit_records = [record.message for record in caplog.records if record.name == "memoryhub.audit"]
    assert any(expected in message for message in audit_records)
    assert all(full_content not in message for message in audit_records)


async def test_the_operator_hard_delete_no_longer_leaves_newer_versions_behind(req):
    first = await req["seed"]("Spilled v1")
    second = await req["new_version"](first.id, "Spilled v2")
    nested = await req["seed"]("Chunk of a branch", parent=second.id, branch="rationale")
    deeper = await req["seed"]("Under the branch", parent=nested.id, branch="description")
    async with req["sessions"]() as db:
        result = await hard_delete_memory(db, memory_id=first.id, tenant_id=TENANT, actor_id="ops", reason="Spill")
    assert result["versions_deleted"] == 2
    assert await _rows(req, MemoryNode, MemoryNode.id.in_([first.id, second.id, nested.id, deeper.id])) == []


def test_the_migration_chain_has_one_head():
    config = Config(str(REPO / "alembic.ini"))
    config.set_main_option("script_location", str(REPO / "alembic"))
    script = ScriptDirectory.from_config(config)
    assert len(script.get_heads()) == 1
