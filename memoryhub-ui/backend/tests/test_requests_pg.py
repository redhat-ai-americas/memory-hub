# ruff: noqa: F811 - the shared fixtures are imported from test_admin_privacy_pg
"""Requests (C2) against a real PostgreSQL database.

Covers submitting each kind of request and what makes it invalid, who may
see a request, withdrawal, the decided transition (self-decision, final
states), races between two sessions on the same request, and that a failed
audit write rolls the change back.

Uses the fixtures of test_admin_privacy_pg.py (project atlas-p: alice and
carol members, bob project admin; alice owns alice-agent; dana has no
grants). Adds two projects: borealis-p (open) and vault-p (invite only).
Skips without the integration database, like that module.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from memoryhub_core.authorization.human import Access, Principal
from memoryhub_core.exceptions import (
    RequestForbiddenError,
    RequestNotOpenError,
    RequestSelfDecisionError,
    RequestValidationError,
)
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.project import Project
from memoryhub_core.models.requests import ReviewRequest
from memoryhub_core.services import requests as request_service
from memoryhub_core.services.memory import delete_memory
from sqlalchemy import select, text, update

from tests.test_admin_privacy_pg import TENANT, database, env  # noqa: F401 - shared fixtures


@pytest.fixture
async def req(env):
    async with env["sessions"]() as db:
        await db.execute(text("delete from review_requests where tenant_id = :t"), {"t": TENANT})
        await db.execute(text("delete from project_memberships where project_id in ('borealis-p', 'vault-p')"))
        await db.execute(text("delete from projects where name in ('borealis-p', 'vault-p')"))
        db.add(Project(name="borealis-p", tenant_id=TENANT, created_by="bob"))
        db.add(Project(name="vault-p", tenant_id=TENANT, created_by="bob", invite_only=True))
        await db.commit()
    return env


def _access(name: str, role: str = "user", **grants) -> Access:
    return Access(principal=Principal(name, role, TENANT), **grants)


async def _rows(env, model, **where):
    async with env["sessions"]() as db:
        stmt = select(model)
        if model is AuditLog:
            stmt = stmt.where(AuditLog.tenant_id == TENANT).order_by(AuditLog.id)
        for key, value in where.items():
            stmt = stmt.where(getattr(model, key) == value)
        return (await db.execute(stmt)).scalars().all()


async def _submit(http, **body):
    return await http.post("/api/me/requests", json=body)


async def test_promotion_request_is_the_requesters_own(req):
    http, act_as = req["http"], req["act_as"]
    personal = await req["seed"]("Prefer metric units", scope="user", owner="alice", actor="alice")
    made = await _submit(http, kind="promotion", memory_id=str(personal.id), target_scope="project",
                         project="atlas-p", reason="The team uses this too")
    assert made.status_code == 201, made.text
    body = made.json()
    assert (body["state"], body["title"], body["from_scope"], body["to_scope"], body["to_label"], body["note"],
            body["waiting_for"]) == ("open", personal.stub, "user", "project", "atlas-p", "The team uses this too",
                                     "review")
    again = await _submit(http, kind="promotion", memory_id=str(personal.id), target_scope="project",
                          project="atlas-p")
    assert again.status_code == 409 and again.json()["detail"]["request_id"] == body["id"]

    mine = (await http.get("/api/me/requests")).json()
    assert [r["id"] for r in mine["items"]] == [body["id"]]
    assert mine["counts"] == {"open": 1, "decided": 0, "withdrawn": 0}
    assert (await http.get(f"/api/me/requests/{body['id']}")).status_code == 200

    created = await _rows(req, AuditLog, event_type="request.created")
    assert [(e.actor_id, e.owner_id, e.scope, e.memory_id, e.event_metadata["request_id"]) for e in created] == [
        ("alice", "alice", "user", personal.id, body["id"])]

    act_as("carol")
    assert (await http.get("/api/me/requests")).json() == {
        "items": [], "counts": {"open": 0, "decided": 0, "withdrawn": 0}}
    assert (await http.get(f"/api/me/requests/{body['id']}")).status_code == 404
    act_as("admin", "admin")
    assert (await http.get("/api/me/requests")).status_code == 403
    assert (await http.get(f"/api/me/requests/{body['id']}")).status_code == 403
    assert (await _submit(http, kind="project_access", project="borealis-p", project_role="member")).status_code == 403


@pytest.mark.parametrize(("who", "body", "status"), [
    # Only a wider scope: a project memory cannot become personal, nor a campaign one.
    ("alice", {"kind": "promotion", "target_scope": "user"}, 422),
    ("alice", {"kind": "shared_knowledge", "target_scope": "campaign"}, 422),
    # A project target needs a project the person belongs to.
    ("alice", {"kind": "promotion", "target_scope": "project", "project": "borealis-p", "memory": "personal"}, 403),
    ("alice", {"kind": "promotion", "target_scope": "project", "project": "no-such-p", "memory": "personal"}, 404),
    ("alice", {"kind": "promotion", "target_scope": "project", "memory": "personal"}, 422),
    # Someone who cannot read the memory does not learn it exists.
    ("dana", {"kind": "promotion", "target_scope": "organizational"}, 404),
    # A reader who may not change the memory cannot promote it.
    ("alice", {"kind": "promotion", "target_scope": "organizational", "memory": "org"}, 403),
])
async def test_invalid_promotions(req, who, body, status):
    project_note = await req["seed"]("Atlas deploys on Fridays")
    org_note = await req["seed"]("Org glossary", scope="organizational", owner="schen", actor="schen")
    personal = await req["seed"]("Prefer metric units", scope="user", owner="alice", actor="alice")
    memory = {"org": org_note, "personal": personal}.get(body.pop("memory", None), project_note)
    req["act_as"](who)
    response = await _submit(req["http"], memory_id=str(memory.id), **body)
    assert response.status_code == status, response.text
    assert await _rows(req, ReviewRequest, tenant_id=TENANT) == []


async def test_only_the_current_active_version_can_be_promoted(req):
    held = await req["seed"]("Held by policy", scope="user", owner="alice", actor="alice")
    older = await req["seed"]("Old wording", scope="user", owner="alice", actor="alice")
    async with req["sessions"]() as db:
        await db.execute(update(MemoryNode).where(MemoryNode.id == held.id).values(status="quarantined"))
        await db.execute(update(MemoryNode).where(MemoryNode.id == older.id).values(is_current=False))
        await db.commit()
    for memory in (held, older):
        response = await _submit(req["http"], kind="promotion", memory_id=str(memory.id),
                                 target_scope="organizational")
        assert response.status_code == 404, response.text
    assert await _rows(req, ReviewRequest, tenant_id=TENANT) == []


@pytest.mark.parametrize("kind", ["promotion", "shared_knowledge"])
async def test_a_personal_memory_can_be_published_directly_to_organizational_scope(req, kind):
    personal = await req["seed"]("Prefer metric units", scope="user", owner="alice", actor="alice")
    made = await _submit(req["http"], kind=kind, memory_id=str(personal.id),
                         target_scope="organizational", reason="Publish for the organization")
    assert made.status_code == 201, made.text
    assert (made.json()["from_scope"], made.json()["to_scope"], made.json()["state"]) == (
        "user", "organizational", "open",
    )
    assert made.json()["project"] is None


async def test_project_access_requests(req):
    http, act_as = req["http"], req["act_as"]
    act_as("dana")
    made = await _submit(http, kind="project_access", project="borealis-p", project_role="member")
    assert made.status_code == 201, made.text
    assert (made.json()["title"], made.json()["waiting_for"], made.json()["memory_id"]) == (
        "Join project borealis-p", "project_owner", None)
    different_role = await _submit(http, kind="project_access", project="borealis-p", project_role="admin")
    assert different_role.status_code == 409
    assert different_role.json()["detail"]["request_id"] == made.json()["id"]
    assert (await _rows(req, ReviewRequest, id=uuid.UUID(made.json()["id"])))[0].project_role == "member"
    # An invite-only project is not shown to non-members, so it is not found.
    assert (await _submit(http, kind="project_access", project="vault-p", project_role="member")).status_code == 404
    assert (await _submit(http, kind="project_access", project="no-such-p", project_role="member")).status_code == 404
    assert (await _submit(http, kind="project_access", project="borealis-p", project_role="owner")).status_code == 422
    act_as("alice")
    assert (await _submit(http, kind="project_access", project="atlas-p", project_role="member")).status_code == 422
    event = (await _rows(req, AuditLog, event_type="request.created"))[0]
    assert (event.actor_id, event.scope, event.memory_id, event.event_metadata["project"]) == (
        "dana", "project", None, "borealis-p")


async def test_restore_requests_are_for_your_own_quarantined_or_deleted_memories(req):
    http, act_as = req["http"], req["act_as"]
    held = await req["seed"]("Held by policy")
    personal = await req["seed"]("Personal and held", scope="user", owner="alice", actor="alice")
    gone = await req["seed"]("Removed by mistake")
    live = await req["seed"]("Still live")
    async with req["sessions"]() as db:
        await db.execute(update(MemoryNode).where(MemoryNode.id.in_([held.id, personal.id]))
                         .values(status="quarantined"))
        await db.commit()
        await delete_memory(gone.id, db, tenant_id=TENANT)
    held_req = await _submit(http, kind="restore", memory_id=str(held.id))
    assert held_req.status_code == 201, held_req.text
    assert (held_req.json()["title"], held_req.json()["from_scope"], held_req.json()["to_scope"]) == (
        held.stub, "quarantined", "project")
    # Moderators review restores and never see personal memories (#667).
    assert (await _submit(http, kind="restore", memory_id=str(personal.id))).status_code == 422
    gone_req = await _submit(http, kind="restore", memory_id=str(gone.id))
    assert gone_req.status_code == 201 and gone_req.json()["from_scope"] == "deleted"
    assert gone_req.json()["title"] == gone.stub
    assert (await _submit(http, kind="restore", memory_id=str(live.id))).status_code == 422
    act_as("carol")  # a project member, but not the author
    assert (await _submit(http, kind="restore", memory_id=str(gone.id))).status_code == 404


async def test_withdraw_is_final_and_frees_the_same_ask(req):
    http, act_as = req["http"], req["act_as"]
    personal = await req["seed"]("Prefer metric units", scope="user", owner="alice", actor="alice")
    ask = {"kind": "shared_knowledge", "memory_id": str(personal.id), "target_scope": "project", "project": "atlas-p"}
    first = (await _submit(http, **ask)).json()
    act_as("carol")
    assert (await http.post(f"/api/me/requests/{first['id']}/withdraw")).status_code == 404
    act_as("alice")
    withdrawn = await http.post(f"/api/me/requests/{first['id']}/withdraw")
    assert withdrawn.status_code == 200, withdrawn.text
    assert (withdrawn.json()["state"], withdrawn.json()["waiting_for"]) == ("withdrawn", None)
    assert withdrawn.json()["withdrawn_at"] is not None
    assert (await http.post(f"/api/me/requests/{first['id']}/withdraw")).status_code == 409
    second = await _submit(http, **ask)
    assert second.status_code == 201 and second.json()["id"] != first["id"]
    counts = (await http.get("/api/me/requests")).json()["counts"]
    assert counts == {"open": 1, "decided": 0, "withdrawn": 1}
    assert [e.event_type for e in await _rows(req, AuditLog, actor_id="alice")] == [
        "request.created", "request.withdrawn", "request.created"]


async def test_decided_is_final_and_never_by_the_requester(req):
    http = req["http"]
    personal = await req["seed"]("Prefer metric units", scope="user", owner="alice", actor="alice")
    made = (await _submit(http, kind="promotion", memory_id=str(personal.id),
                          target_scope="project", project="atlas-p")).json()
    request_id = uuid.UUID(made["id"])
    with pytest.raises(TypeError, match="authorize"):
        await request_service.mark_decided(None, request_id, tenant_id=TENANT, decided_by="bob",
                                           outcome="approved", reason="Approved")
    with pytest.raises(TypeError, match="reason"):
        await request_service.mark_decided(None, request_id, tenant_id=TENANT, decided_by="bob",
                                           outcome="approved", authorize=lambda _: None)
    for invalid_reason in (None, "", "   ", "x" * (request_service.MAX_REASON + 1)):
        with pytest.raises(RequestValidationError, match="reason"):
            await request_service.mark_decided(None, request_id, tenant_id=TENANT, decided_by="bob",
                                               outcome="approved", reason=invalid_reason, authorize=lambda _: None)
    async with req["sessions"]() as db:
        with pytest.raises(RequestSelfDecisionError):
            await request_service.mark_decided(db, request_id, tenant_id=TENANT, decided_by="alice",
                                               outcome="approved", reason="Self review", authorize=lambda _: None)
        await db.rollback()
    async with req["sessions"]() as db:
        def deny(_request):
            raise RequestForbiddenError("Reviewer is not authorized")

        with pytest.raises(RequestForbiddenError, match="Reviewer is not authorized"):
            await request_service.mark_decided(db, request_id, tenant_id=TENANT, decided_by="carol",
                                               outcome="rejected", reason="Rejected", authorize=deny)
        await db.rollback()
    assert [r.state for r in await _rows(req, ReviewRequest, id=request_id)] == ["open"]
    seen = []
    async with req["sessions"]() as db:
        await request_service.mark_decided(db, request_id, tenant_id=TENANT, decided_by="bob", outcome="rejected",
                                           reason="  Personal preference  ", authorize=seen.append)
        await db.commit()
    assert [r.id for r in seen] == [request_id]
    body = (await http.get(f"/api/me/requests/{made['id']}")).json()
    assert (body["state"], body["outcome"], body["decided_by"], body["reason"]) == (
        "decided", "rejected", "bob", "Personal preference")
    assert (await http.post(f"/api/me/requests/{made['id']}/withdraw")).status_code == 409
    async with req["sessions"]() as db:
        with pytest.raises(RequestNotOpenError):
            await request_service.mark_decided(db, request_id, tenant_id=TENANT, decided_by="bob",
                                               outcome="approved", reason="Already decided", authorize=seen.append)
    decided = (await _rows(req, AuditLog, event_type="request.decided"))[0]
    # The requester sees others' decisions on their requests through owner_id.
    assert (decided.actor_id, decided.owner_id, decided.event_metadata["outcome"]) == ("bob", "alice", "rejected")


async def test_a_decision_and_a_withdrawal_racing_end_in_one_final_state(req):
    personal = await req["seed"]("Prefer metric units", scope="user", owner="alice", actor="alice")
    made = (await _submit(req["http"], kind="promotion", memory_id=str(personal.id),
                          target_scope="project", project="atlas-p")).json()
    request_id = uuid.UUID(made["id"])
    alice = _access("alice", agents={"alice-agent"}, human_projects={"atlas-p"})
    decided_locked = asyncio.Event()

    async def decide():
        async with req["sessions"]() as db:
            await request_service.mark_decided(db, request_id, tenant_id=TENANT, decided_by="bob",
                                               outcome="approved", reason="Ready to publish", authorize=lambda _: None)
            decided_locked.set()
            await asyncio.sleep(0.3)  # hold the row lock while the withdrawal waits for it
            await db.commit()
            return "decided"

    async def withdraw():
        await decided_locked.wait()
        async with req["sessions"]() as db:
            try:
                await request_service.withdraw_request(db, alice, request_id)
                await db.commit()
                return "withdrawn"
            except RequestNotOpenError:
                await db.rollback()
                return "refused"

    assert sorted(await asyncio.gather(decide(), withdraw())) == ["decided", "refused"]
    assert [r.state for r in await _rows(req, ReviewRequest, id=request_id)] == ["decided"]


async def test_two_identical_submissions_at_once_leave_one_open_request(req):
    personal = await req["seed"]("Prefer metric units", scope="user", owner="alice", actor="alice")
    alice = _access("alice", agents={"alice-agent"}, human_projects={"atlas-p"})

    async def submit():
        async with req["sessions"]() as db:
            try:
                await request_service.create_request(db, alice, kind="promotion", memory_id=personal.id,
                                                     target_scope="project", project="atlas-p")
                await db.commit()
                return "created"
            except request_service.DuplicateRequestError:
                await db.rollback()
                return "duplicate"

    assert sorted(await asyncio.gather(submit(), submit())) == ["created", "duplicate"]
    assert len(await _rows(req, ReviewRequest, tenant_id=TENANT)) == 1


async def test_a_failed_audit_write_rolls_the_change_back(req, monkeypatch):
    personal = await req["seed"]("Prefer metric units", scope="user", owner="alice", actor="alice")
    made = (await _submit(req["http"], kind="promotion", memory_id=str(personal.id),
                          target_scope="project", project="atlas-p")).json()
    request_id = uuid.UUID(made["id"])

    def broken_audit(session, *, actor_id, tenant_id, event_type, scope, owner_id, memory_id=None, metadata=None):
        # event_type is NOT NULL: the audit row fails at commit, as a real audit failure would.
        session.add(AuditLog(event_type=None, actor_id=actor_id, driver_id=actor_id, scope=scope, owner_id=owner_id,
                             memory_id=memory_id, decision="allowed", tenant_id=tenant_id))

    monkeypatch.setattr(request_service, "stage_event", broken_audit)
    async with req["sessions"]() as db:
        with pytest.raises(Exception):  # noqa: B017 - the NOT NULL violation of the audit row
            await request_service.mark_decided(db, request_id, tenant_id=TENANT, decided_by="bob",
                                               outcome="approved", reason="Ready to publish", authorize=lambda _: None)
            await db.commit()
        await db.rollback()
    assert [r.state for r in await _rows(req, ReviewRequest, id=request_id)] == ["open"]
    assert await _rows(req, AuditLog, event_type="request.decided") == []
