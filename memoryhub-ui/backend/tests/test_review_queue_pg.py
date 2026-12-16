# ruff: noqa: F811 - the shared fixtures are imported from test_admin_privacy_pg
"""Review queue against a real PostgreSQL database.

Covers who sees and decides each request (and that the SQL filter and the
Python rule agree), redaction of personal memories in an Admin's queue,
delegation of each approved change to the service that owns it,
the lifecycle contract, assignment, two reviewers deciding at
once, and that a failed audit write rolls back both the decision and the
change.

Fixtures from test_admin_privacy_pg.py: project atlas-p with alice and carol
as members and bob as project admin; ``admin`` is a platform Admin who is a
project admin of atlas-p and moderates project and organizational scope.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from memoryhub_core.authorization.human import Access, Principal
from memoryhub_core.exceptions import (
    DecisionUnavailableError,
    RequestNotFoundError,
    RequestNotOpenError,
    RequestValidationError,
)
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.contradiction import ContradictionReport
from memoryhub_core.models.memory import MemoryNode, MemoryRelationship
from memoryhub_core.models.project import ProjectMembership
from memoryhub_core.models.requests import ReviewRequest
from memoryhub_core.queries import review_queue as queue_queries
from memoryhub_core.queries import summaries as summary_queries
from memoryhub_core.services import requests as request_service
from memoryhub_core.services import review_queue
from memoryhub_core.services.embeddings import MockEmbeddingService
from memoryhub_core.services.memory import delete_memory
from sqlalchemy import delete, select, text, update

from tests.test_admin_privacy_pg import TENANT, database, env  # noqa: F401 - shared fixtures
from tests.test_requests_pg import req  # noqa: F401 - adds borealis-p and vault-p, clears requests

ALICE = Access(principal=Principal("alice", "user", TENANT), agents={"alice-agent"}, human_projects={"atlas-p"})
BOB = Access(principal=Principal("bob", "user", TENANT), human_projects={"atlas-p"},
             human_project_admins={"atlas-p"})
ERIN_ADMIN = Access(principal=Principal("erin", "admin", TENANT), human_projects={"atlas-p"},
                    human_project_admins={"atlas-p"})
CAROL = Access(principal=Principal("carol", "user", TENANT), human_projects={"atlas-p"})
DANA = Access(principal=Principal("dana", "user", TENANT))
MODERATOR = dict(human_projects={"atlas-p"}, human_project_admins={"atlas-p"},
                 moderation_scopes={"project", "organizational"})
ADMIN = Access(principal=Principal("admin", "admin", TENANT), **MODERATOR)
ADMIN2 = Access(principal=Principal("admin2", "admin", TENANT), **MODERATOR)
PUBLISHER = Access(principal=Principal("publisher", "admin", TENANT), **MODERATOR,
                   admin_write_scopes={"organizational"})


@pytest.fixture(autouse=True)
async def live_reviewers(req):
    """Review grants and project memberships must describe the same live role."""
    async with req["sessions"]() as db:
        for name in ("admin", "admin2"):
            db.add(ProjectMembership(project_id="atlas-p", user_id=name, role="admin", joined_by="bob"))
        await db.commit()


async def _rows(env, model, *where):
    async with env["sessions"]() as db:
        stmt = select(model).where(*where)
        if model is AuditLog:
            stmt = stmt.where(AuditLog.tenant_id == TENANT).order_by(AuditLog.id)
        return (await db.execute(stmt)).scalars().all()


async def _submit(env, access, **kwargs):
    async with env["sessions"]() as db:
        request = await request_service.create_request(db, access, **kwargs)
        await db.commit()
        return request.id


async def _decide(env, access, request_id, *, approve=True, reason="Reviewed", lifecycle=None):
    async with env["sessions"]() as db:
        request = await review_queue.decide(db, access, request_id, approve=approve, reason=reason,
                                            embedding_service=MockEmbeddingService(), lifecycle=lifecycle)
        await db.commit()
        await review_queue.run_post_commit_work(db)
        return request


class FakeLifecycle:
    """The C7 contract: change the memory in the caller's transaction, never commit."""

    def __init__(self):
        self.calls = []

    async def restore_deleted(self, session, *, memory_id, tenant_id, actor_id):
        self.calls.append(("restore", memory_id, actor_id, session.in_transaction()))
        await session.execute(update(MemoryNode).where(MemoryNode.id == memory_id, MemoryNode.tenant_id == tenant_id)
                              .values(deleted_at=None))

    async def hard_delete(self, session, *, memory_id, tenant_id, actor_id, reason):
        self.calls.append(("hard_delete", memory_id, actor_id, session.in_transaction()))
        await session.execute(delete(MemoryNode).where(MemoryNode.id == memory_id, MemoryNode.tenant_id == tenant_id))


async def test_admin_reviews_owner_requested_promotion_in_open_details_only(req):
    http, act_as = req["http"], req["act_as"]
    personal = await req["seed"]("Prefer metric units", scope="user", owner="alice", actor="alice")
    made = (await http.post("/api/me/requests", json={
        "kind": "promotion", "memory_id": str(personal.id), "target_scope": "project", "project": "atlas-p",
        "reason": "The team uses metric too"})).json()

    act_as("admin", "admin")
    queue = (await http.get("/api/review")).json()
    assert [(i["id"], i["kind"], i["title"], i["memory"]) for i in queue["items"]] == [
        (made["id"], "promotion", "Personal memory promotion request", None)]
    assert all(queue["items"][0][field] is None for field in
               ("requested_by", "requested_at", "reason", "memory_id", "memory_scope_id"))
    assert str(personal.id) not in str(queue)
    assert "Prefer metric units" not in str(queue)
    assert queue["counts"]["promotion"] == 1
    opened = (await http.get(f"/api/review/{made['id']}")).json()
    assert opened["history"] == []
    assert opened["memory"]["id"] == str(personal.id)
    assert opened["memory"]["content"] == "Prefer metric units"

    # A project manager without the platform Admin role cannot decide the request.
    for who, role in (("carol", "user"), ("bob", "user")):
        act_as(who, role)
        body = (await http.get("/api/review")).json()
        assert body["items"] == [] and body["counts"]["promotion"] == 0, who
        assert (await http.get("/api/nav-counts")).json()["review_queue"] == 0, who
        assert (await http.get(f"/api/review/{made['id']}")).status_code == 404
        assert (await http.post(f"/api/review/{made['id']}/decision", json={
            "decision": "approve", "comment": "Reviewed"})).status_code == 404

    act_as("admin", "admin")
    decided = await http.post(f"/api/review/{made['id']}/decision", json={"decision": "approve", "comment": "Yes"})
    assert decided.json() == {"id": made["id"], "state": "decided", "outcome": "approved"}
    published = (await _rows(req, AuditLog, AuditLog.event_type == "request.decided"))[0].event_metadata
    copy = (await _rows(req, MemoryNode, MemoryNode.id == uuid.UUID(published["published_memory_id"])))[0]
    assert (copy.scope, copy.scope_id, copy.owner_id, copy.content) == ("project", "atlas-p", "alice",
                                                                        "Prefer metric units")
    link = await _rows(req, MemoryRelationship, MemoryRelationship.source_id == copy.id)
    assert [(r.target_id, r.relationship_type) for r in link] == [(personal.id, "derived_from")]
    act_as("alice")
    mine = (await http.get(f"/api/me/requests/{made['id']}")).json()
    assert (mine["state"], mine["outcome"], mine["decided_by"], mine["reason"]) == (
        "decided", "approved", "admin", "Yes",
    )
    # The requester sees the reviewer's read and decision in their activity (C1 reads owner_id).
    assert {(e.actor_id, e.owner_id) for e in await _rows(
        req, AuditLog, AuditLog.event_type.in_(["request.read", "request.decided"]))} == {("admin", "alice")}


async def test_review_list_is_metadata_only_until_open_and_content_closes_after_decision(req):
    note = await req["seed"]("Sensitive deployment detail")
    request_id = await _submit(req, ALICE, kind="promotion", memory_id=note.id,
                               target_scope="organizational")
    http, act_as = req["http"], req["act_as"]
    act_as("publisher", "admin")

    listed = (await http.get("/api/review")).json()["items"][0]
    assert listed["memory"] is None
    assert listed["title"] == "Publish memory to organizational"
    assert "Sensitive deployment detail" not in str(listed)

    opened = (await http.get(f"/api/review/{request_id}")).json()
    assert opened["memory"]["content"] == "Sensitive deployment detail"
    assert len(await _rows(req, AuditLog, AuditLog.event_type == "request.read")) == 1

    await _decide(req, PUBLISHER, request_id)
    after_decision = (await http.get(f"/api/review/{request_id}")).json()
    assert after_decision["memory"] is None
    assert "Sensitive deployment detail" not in str(after_decision)


async def test_project_publication_rechecks_the_reviewers_live_manager_role(req):
    personal = await req["seed"]("Promote only while the reviewer is a live manager", scope="user",
                                 owner="alice", actor="alice")
    request_id = await _submit(req, ALICE, kind="promotion", memory_id=personal.id,
                               target_scope="project", project="atlas-p")
    async with req["sessions"]() as db:
        await db.execute(delete(ProjectMembership).where(
            ProjectMembership.project_id == "atlas-p", ProjectMembership.user_id == "admin",
        ))
        await db.commit()

    with pytest.raises(RequestValidationError, match="no longer publish"):
        await _decide(req, ADMIN, request_id)
    assert [r.state for r in await _rows(req, ReviewRequest, ReviewRequest.id == request_id)] == ["open"]
    assert not await _rows(req, MemoryNode, MemoryNode.content == personal.content,
                           MemoryNode.scope == "project", MemoryNode.scope_id == "atlas-p")


async def test_promotion_extraction_runs_only_after_the_review_transaction_commits(req, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from memoryhub_core.services import memory as memory_service

    settings = SimpleNamespace(
        entity_extraction_enabled=True,
        s3_threshold_bytes=102400,
        s3_prefix_chars=1000,
    )
    monkeypatch.setattr(memory_service, "AppSettings", lambda: settings)
    monkeypatch.setattr(review_queue, "AppSettings", lambda: settings)
    promoted_ids = []

    async def observe_committed_memory(**kwargs):
        promoted = await req["fetch"](kwargs["memory_id"])
        assert promoted.content == kwargs["content"]
        promoted_ids.append(kwargs["memory_id"])

    trigger = AsyncMock(side_effect=observe_committed_memory)
    monkeypatch.setattr(review_queue, "trigger_extraction", trigger)
    monkeypatch.setattr("memoryhub_core.services.extraction_runner.trigger_extraction", trigger)

    personal = await req["seed"]("Publish and then extract", scope="user", owner="alice", actor="alice")
    request_id = await _submit(req, ALICE, kind="promotion", memory_id=personal.id,
                               target_scope="organizational")
    # The fixture seed commits a normal memory and may extract entities. This
    # test is about the promoted copy, so clear the setup call from both checks.
    trigger.reset_mock()
    promoted_ids.clear()
    async with req["sessions"]() as db:
        await review_queue.decide(
            db, PUBLISHER, request_id, approve=True, reason="Reviewed",
            embedding_service=MockEmbeddingService(),
        )
        trigger.assert_not_awaited()
        await db.commit()
        trigger.assert_not_awaited()
        await review_queue.run_post_commit_work(db)

    trigger.assert_awaited_once()
    assert len(promoted_ids) == 1
    event = (await _rows(req, AuditLog, AuditLog.event_type == "request.decided"))[0]
    assert str(promoted_ids[0]) == event.event_metadata["published_memory_id"]


async def test_s3_promotion_preserves_full_content_for_copy_and_extraction(req, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from memoryhub_core.services import memory as memory_service

    class FakeS3Adapter:
        def __init__(self):
            self.objects = {}

        async def get_content(self, content_ref):
            return self.objects[content_ref]

        async def put_content(self, tenant_id, memory_id, version_id, content):
            content_ref = f"{tenant_id}/{memory_id}/{version_id}"
            self.objects[content_ref] = content
            return content_ref

    full_content = "Full S3-backed source content that must survive publication. " * 6
    prefix_chars = 28
    s3 = FakeS3Adapter()
    settings = SimpleNamespace(
        entity_extraction_enabled=True,
        s3_threshold_bytes=32,
        s3_prefix_chars=prefix_chars,
    )
    monkeypatch.setattr(memory_service, "AppSettings", lambda: settings)
    monkeypatch.setattr(review_queue, "AppSettings", lambda: settings)

    source = await req["seed"](full_content, scope="user", owner="alice", actor="alice")
    source_ref = f"{TENANT}/{source.id}/source-version"
    s3.objects[source_ref] = full_content
    async with req["sessions"]() as db:
        source_row = await db.get(MemoryNode, source.id)
        source_row.content = full_content[:prefix_chars]
        source_row.storage_type = "s3"
        source_row.content_ref = source_ref
        await db.commit()

    request_id = await _submit(
        req, ALICE, kind="promotion", memory_id=source.id,
        target_scope="organizational",
    )

    observed = []

    async def observe_committed_copy(**kwargs):
        promoted = await req["fetch"](kwargs["memory_id"])
        assert promoted.storage_type == "s3"
        assert kwargs["content"] == full_content
        assert s3.objects[promoted.content_ref] == full_content
        observed.append(kwargs["memory_id"])

    trigger = AsyncMock(side_effect=observe_committed_copy)
    monkeypatch.setattr(review_queue, "trigger_extraction", trigger)
    monkeypatch.setattr("memoryhub_core.services.extraction_runner.trigger_extraction", trigger)

    async with req["sessions"]() as db:
        await review_queue.decide(
            db, PUBLISHER, request_id, approve=True, reason="Reviewed",
            embedding_service=MockEmbeddingService(), s3_adapter=s3,
        )
        trigger.assert_not_awaited()
        await db.commit()
        await review_queue.run_post_commit_work(db)

    trigger.assert_awaited_once()
    assert len(observed) == 1


async def test_organizational_publishing_needs_an_admin_who_can_write_it_and_see_the_memory(req):
    note = await req["seed"]("Atlas deploys on Fridays")
    request_id = await _submit(req, ALICE, kind="shared_knowledge", memory_id=note.id, target_scope="organizational")
    for reviewer in (BOB, ADMIN):  # no organizational write grant
        with pytest.raises(RequestNotFoundError):
            await _decide(req, reviewer, request_id)
    await _decide(req, PUBLISHER, request_id)
    published = (await _rows(req, MemoryNode, MemoryNode.scope == "organizational", MemoryNode.tenant_id == TENANT,
                             MemoryNode.content == "Atlas deploys on Fridays"))
    assert len(published) == 1 and published[0].owner_id == "alice"

    personal = await req["seed"]("Personal organizational proposal", scope="user", owner="alice", actor="alice")
    personal_request = await _submit(req, ALICE, kind="promotion", memory_id=personal.id,
                                     target_scope="organizational")
    await _decide(req, PUBLISHER, personal_request)
    published_personal = await _rows(
        req, MemoryNode, MemoryNode.scope == "organizational", MemoryNode.tenant_id == TENANT,
        MemoryNode.content == "Personal organizational proposal",
    )
    assert len(published_personal) == 1 and published_personal[0].owner_id == "alice"


async def test_project_access_approval_adds_the_membership_and_rejection_does_not(req):
    first = await _submit(req, DANA, kind="project_access", project="atlas-p", project_role="member")
    async with req["sessions"]() as db:
        assert (await summary_queries.navigation_counts(db, BOB))[1] == 0
        assert (await summary_queries.navigation_counts(db, ADMIN))[1] == 1
        assert (await summary_queries.navigation_counts(db, DANA))[1] == 0
    await _decide(req, ADMIN, first, approve=False)
    async with req["sessions"]() as db:
        assert (await summary_queries.navigation_counts(db, BOB))[1] == 0
    assert await _rows(req, ProjectMembership, ProjectMembership.user_id == "dana") == []
    second = await _submit(req, DANA, kind="project_access", project="atlas-p", project_role="member")
    await _decide(req, ADMIN, second)
    rows = await _rows(req, ProjectMembership, ProjectMembership.user_id == "dana")
    assert [(m.project_id, m.role, m.joined_by) for m in rows] == [("atlas-p", "member", "admin")]
    with pytest.raises(RequestNotOpenError):
        await _decide(req, ADMIN, second)


async def test_restore_from_quarantine_is_decided_by_a_moderator(req):
    held = await req["seed"]("Held by policy")
    async with req["sessions"]() as db:
        await db.execute(update(MemoryNode).where(MemoryNode.id == held.id).values(status="quarantined"))
        await db.commit()
    request_id = await _submit(req, ALICE, kind="restore", memory_id=held.id)
    req["act_as"]("admin", "admin")
    followups = (await req["http"].get("/api/review", params={
        "kind": "restore", "memory_status": "quarantined",
    })).json()
    assert followups["total"] == followups["quarantine_followups"] == 1
    assert [item["id"] for item in followups["items"]] == [str(request_id)]
    with pytest.raises(RequestNotFoundError):  # a project admin without the moderator role
        await _decide(req, BOB, request_id)
    await _decide(req, ADMIN, request_id)
    assert (await req["http"].get("/api/review", params={
        "kind": "restore", "memory_status": "quarantined",
    })).json()["quarantine_followups"] == 0
    assert [m.status for m in await _rows(req, MemoryNode, MemoryNode.id == held.id)] == ["active"]


async def test_deletion_restore_and_hard_delete_go_through_the_lifecycle_contract(req):
    http, act_as = req["http"], req["act_as"]
    gone = await req["seed"]("Removed by mistake")
    async with req["sessions"]() as db:
        await delete_memory(gone.id, db, tenant_id=TENANT)
    restore_id = await _submit(req, ALICE, kind="restore", memory_id=gone.id)
    # Without C7 the decision is refused and nothing changes.
    act_as("admin", "admin")
    refused = await http.post(f"/api/review/{restore_id}/decision", json={
        "decision": "approve", "comment": "Reviewed"})
    assert refused.status_code == 501
    assert [r.state for r in await _rows(req, ReviewRequest, ReviewRequest.id == restore_id)] == ["open"]
    lifecycle = FakeLifecycle()
    await _decide(req, ADMIN, restore_id, lifecycle=lifecycle)
    assert lifecycle.calls == [("restore", gone.id, "admin", True)]
    assert [m.deleted_at for m in await _rows(req, MemoryNode, MemoryNode.id == gone.id)] == [None]

    target = await req["seed"]("Leaked credential")
    raised = await http.post(f"/api/memory/{target.id}/hard-delete-request", json={"reason": "Credential leak"})
    assert raised.status_code == 201, raised.text
    hard_id = uuid.UUID(raised.json()["id"])
    assert (await http.post(f"/api/memory/{target.id}/hard-delete-request",
                            json={"reason": "Again"})).status_code == 409
    with pytest.raises(RequestNotFoundError):  # two people: the moderator who asked cannot decide
        await _decide(req, ADMIN, hard_id, lifecycle=lifecycle)
    await _decide(req, ADMIN2, hard_id, lifecycle=lifecycle)
    assert lifecycle.calls[-1] == ("hard_delete", target.id, "admin2", True)
    assert await _rows(req, MemoryNode, MemoryNode.id == target.id) == []
    request = (await _rows(req, ReviewRequest, ReviewRequest.id == hard_id))[0]
    assert (request.state, request.outcome, request.memory_id) == ("decided", "approved", None)
    act_as("alice")
    assert (await http.post(f"/api/memory/{target.id}/hard-delete-request",
                            json={"reason": "x"})).status_code == 403


async def test_assignment(req):
    http, act_as = req["http"], req["act_as"]
    request_id = await _submit(req, DANA, kind="project_access", project="atlas-p", project_role="member")
    act_as("admin", "admin")
    taken = await http.post(f"/api/review/{request_id}/assign", json={"take": True})
    assert taken.json()["assigned_to"] == "admin"
    assigned_page = (await http.get("/api/review", params={"assigned": "me"})).json()
    assert [i["id"] for i in assigned_page["items"]] == [str(request_id)]
    assert assigned_page["assigned_to_me"] == 1
    assert (await http.get("/api/review", params={"assigned": "unassigned"})).json()["items"] == []
    act_as("carol")
    assert (await http.post(f"/api/review/{request_id}/assign", json={"take": True})).status_code == 404
    async with req["sessions"]() as db:  # another platform admin can hand it back
        await review_queue.assign(db, ADMIN2, request_id, take=False)
        await db.commit()
    act_as("admin", "admin")
    unassigned_page = (await http.get("/api/review", params={"assigned": "unassigned"})).json()
    assert unassigned_page["items"][0]["assigned_to"] is None
    assert unassigned_page["assigned_to_me"] == 0
    await _decide(req, ADMIN, request_id, approve=False)
    assert (await http.post(f"/api/review/{request_id}/assign", json={"take": True})).status_code == 409
    events = [e.event_type for e in await _rows(req, AuditLog, AuditLog.event_type.like("request.%"))]
    assert events == ["request.created", "request.assigned", "request.unassigned", "request.decided"]


async def test_decision_requires_a_reason_before_applying_the_change(req):
    request_id = await _submit(req, DANA, kind="project_access", project="atlas-p", project_role="member")
    req["act_as"]("admin", "admin")
    for body in ({"decision": "approve"}, {"decision": "reject", "comment": ""},
                 {"decision": "approve", "comment": "   "}):
        response = await req["http"].post(f"/api/review/{request_id}/decision", json=body)
        assert response.status_code == 422, response.text
    async with req["sessions"]() as db:
        with pytest.raises(RequestValidationError, match="reason"):
            await review_queue.decide(db, ADMIN, request_id, approve=True, reason="  ")
        await db.rollback()
    assert [r.state for r in await _rows(req, ReviewRequest, ReviewRequest.id == request_id)] == ["open"]
    assert await _rows(req, ProjectMembership, ProjectMembership.user_id == "dana") == []
    assert await _rows(req, AuditLog, AuditLog.event_type == "request.decided") == []


async def test_two_reviewers_deciding_at_once_apply_the_change_once(req):
    request_id = await _submit(req, DANA, kind="project_access", project="atlas-p", project_role="member")
    first_locked = asyncio.Event()

    async def decide(reviewer, *, hold):
        async with req["sessions"]() as db:
            try:
                await review_queue.decide(db, reviewer, request_id, approve=True, reason="Reviewed")
                if hold:
                    first_locked.set()
                    await asyncio.sleep(0.3)  # keep the row lock while the other reviewer waits for it
                await db.commit()
                return "decided"
            except RequestNotOpenError:
                await db.rollback()
                return "refused"

    async def second():
        await first_locked.wait()
        return await decide(ADMIN2, hold=False)

    assert sorted(await asyncio.gather(decide(ADMIN, hold=True), second())) == ["decided", "refused"]
    assert len(await _rows(req, ProjectMembership, ProjectMembership.user_id == "dana")) == 1
    assert len(await _rows(req, AuditLog, AuditLog.event_type == "request.decided")) == 1


async def test_a_failed_audit_write_rolls_back_the_decision_and_the_change(req, monkeypatch):
    request_id = await _submit(req, DANA, kind="project_access", project="atlas-p", project_role="member")

    def broken_audit(session, *, actor_id, tenant_id, event_type, scope, owner_id, memory_id=None, metadata=None):
        session.add(AuditLog(event_type=None, actor_id=actor_id, driver_id=actor_id, scope=scope, owner_id=owner_id,
                             memory_id=memory_id, decision="allowed", tenant_id=tenant_id))

    monkeypatch.setattr(request_service, "stage_event", broken_audit)
    async with req["sessions"]() as db:
        with pytest.raises(Exception):  # noqa: B017 - the NOT NULL violation of the audit row
            await review_queue.decide(db, ADMIN, request_id, approve=True, reason="Reviewed")
            await db.commit()
        await db.rollback()
    assert [r.state for r in await _rows(req, ReviewRequest, ReviewRequest.id == request_id)] == ["open"]
    assert await _rows(req, ProjectMembership, ProjectMembership.user_id == "dana") == []


async def test_a_lifecycle_change_that_fails_leaves_the_request_open(req):
    gone = await req["seed"]("Removed by mistake")
    async with req["sessions"]() as db:
        await delete_memory(gone.id, db, tenant_id=TENANT)
    request_id = await _submit(req, ALICE, kind="restore", memory_id=gone.id)

    class Broken(FakeLifecycle):
        async def restore_deleted(self, session, **kwargs):
            raise DecisionUnavailableError("lifecycle failed")

    with pytest.raises(DecisionUnavailableError):
        await _decide(req, ADMIN, request_id, lifecycle=Broken())
    assert [r.state for r in await _rows(req, ReviewRequest, ReviewRequest.id == request_id)] == ["open"]


async def test_the_queue_filter_and_the_reviewer_rule_agree(req):
    personal = await req["seed"]("Prefer metric units", scope="user", owner="alice", actor="alice")
    direct_personal = await req["seed"]("Direct organizational proposal", scope="user", owner="alice", actor="alice")
    note = await req["seed"]("Atlas deploys on Fridays")
    held = await req["seed"]("Held by policy")
    org = await req["seed"]("Org glossary", scope="organizational", owner="admin", actor="admin")
    async with req["sessions"]() as db:
        await db.execute(update(MemoryNode).where(MemoryNode.id == held.id).values(status="quarantined"))
        await db.commit()
    await _submit(req, ALICE, kind="promotion", memory_id=personal.id, target_scope="project", project="atlas-p")
    await _submit(req, ALICE, kind="promotion", memory_id=direct_personal.id, target_scope="organizational")
    await _submit(req, ALICE, kind="shared_knowledge", memory_id=note.id, target_scope="organizational")
    await _submit(req, DANA, kind="project_access", project="atlas-p", project_role="member")
    await _submit(req, DANA, kind="project_access", project="borealis-p", project_role="member")
    await _submit(req, ALICE, kind="restore", memory_id=held.id)
    for memory in (note, org):
        async with req["sessions"]() as db:
            await request_service.create_hard_delete_request(db, ADMIN, memory.id, reason="Test")
            await db.commit()
    everything = await _rows(req, ReviewRequest, ReviewRequest.tenant_id == TENANT)
    assert len(everything) == 8
    for access in (ALICE, BOB, CAROL, DANA, ADMIN, ADMIN2, PUBLISHER):
        async with req["sessions"]() as db:
            _, listed = await queue_queries.queue(db, access, state="all")
        expected = {r.id for r in everything if access.can_decide_request(r)}
        assert {r.id for r in listed} == expected, access.principal.username
        if access.principal.role != "admin":
            assert not listed
    async with req["sessions"]() as db:
        publisher_queue = (await queue_queries.queue(db, PUBLISHER, state="all"))[1]
    assert any(r.memory_id == direct_personal.id and r.target_scope == "organizational"
               for r in publisher_queue)
    async with req["sessions"]() as db:
        # admin2 moderates atlas-p (restore, the project hard delete) and administers it (joining).
        # The organizational hard delete needs the memory's owner as moderator, as can_moderate does.
        listed = (await queue_queries.queue(db, ADMIN2, state="all"))[1]
    assert sorted((r.kind, r.memory_scope) for r in listed) == [
        ("hard_delete", "project"), ("project_access", None), ("promotion", "user"),
        ("restore", "project")]


async def test_contradictions_are_listed_but_decided_on_their_own_path(req):
    http, act_as = req["http"], req["act_as"]
    note = await req["seed"]("Atlas deploys on Fridays")
    async with req["sessions"]() as db:
        report = ContradictionReport(memory_id=note.id, observed_behavior="Deploys moved to Thursdays",
                                     confidence=0.8, reporter="carol", tenant_id=TENANT)
        db.add(report)
        await db.commit()
    act_as("admin", "admin")
    body = (await http.get("/api/review")).json()
    assert [(c["id"], c["kind"], c["decide_at"]) for c in body["contradictions"]] == [
        (str(report.id), "contradiction", f"/api/contradictions/{report.id}")]
    assert body["counts"]["contradiction"] == 1
    assert (await http.post(f"/api/review/{report.id}/decision", json={
        "decision": "approve", "comment": "Reviewed"})).status_code == 404
    act_as("carol")
    assert (await http.get("/api/review")).json()["contradictions"] == []


async def test_project_access_goes_through_project_governance(req):
    """Approving access adds the membership with the same rules and audit as any membership change."""
    request_id = await _submit(req, DANA, kind="project_access", project="atlas-p", project_role="viewer")
    await _decide(req, ADMIN, request_id)
    [member] = await _rows(req, ProjectMembership, ProjectMembership.user_id == "dana")
    assert (member.project_id, member.role, member.joined_by) == ("atlas-p", "viewer", "admin")
    [added] = await _rows(req, AuditLog, AuditLog.event_type == "project.member_added")
    assert (added.actor_id, added.event_metadata) == (
        "admin", {"project_id": "atlas-p", "via": "review", "user_id": "dana", "role": "viewer"})


async def test_project_access_rechecks_the_reviewers_live_role(req):
    """An Admin's stale project grant cannot bypass the live membership check."""
    request_id = await _submit(req, DANA, kind="project_access", project="atlas-p", project_role="member")
    with pytest.raises(RequestValidationError, match="no longer grant"):
        await _decide(req, ERIN_ADMIN, request_id)
    assert [r.state for r in await _rows(req, ReviewRequest, ReviewRequest.id == request_id)] == ["open"]
    # Ownership is never requested: only an owner grants it, through a role change.
    with pytest.raises(RequestValidationError, match="must be one of: admin, member, viewer"):
        await _submit(req, DANA, kind="project_access", project="atlas-p", project_role="owner")
    assert await _rows(req, ProjectMembership, ProjectMembership.user_id == "dana") == []


async def test_project_access_to_an_archived_project_is_refused(req):
    request_id = await _submit(req, DANA, kind="project_access", project="atlas-p", project_role="member")
    async with req["sessions"]() as db:
        await db.execute(text("update projects set archived_at = now(), archived_by = 'bob' where name = 'atlas-p'"))
        await db.commit()
    try:
        with pytest.raises(RequestValidationError, match="archived"):
            await _decide(req, ADMIN, request_id)
    finally:
        async with req["sessions"]() as db:
            await db.execute(text("update projects set archived_at = null, archived_by = null where name = 'atlas-p'"))
            await db.commit()
    assert await _rows(req, ProjectMembership, ProjectMembership.user_id == "dana") == []
