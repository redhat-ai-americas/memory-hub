# ruff: noqa: F811 - the shared request fixture is imported below
"""Owner invitations grant one private publication proposal, with revocation."""

import pytest
from memoryhub_core.authorization.human import Access, Principal
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.personal_sharing import PersonalPromotionInvitation
from memoryhub_core.services import personal_sharing
from sqlalchemy import select, text

from tests.test_admin_privacy_pg import database, env  # noqa: F401 - shared PostgreSQL fixtures
from tests.test_requests_pg import req  # noqa: F401 - shared request fixture


@pytest.fixture(autouse=True)
async def clear_sharing(req):
    async with req["sessions"]() as db:
        await db.execute(text("delete from personal_promotion_invitations where tenant_id = 'tenant-privacy'"))
        await db.execute(text("delete from personal_sharing_preferences where tenant_id = 'tenant-privacy'"))
        await db.commit()


async def test_owner_invitation_is_required_and_scoped_to_one_memory(req):
    http, act_as = req["http"], req["act_as"]
    invited = await req["seed"]("Shared calibration note", scope="user", owner="alice", actor="alice")
    other = await req["seed"]("Private reminder", scope="user", owner="alice", actor="alice")
    body = {"memory_id": str(invited.id), "recipient": "carol"}
    assert (await http.post("/api/me/promotion-invitations", json=body)).status_code == 403
    assert (await http.patch("/api/me/promotion-sharing", json={"enabled": True})).json() == {"enabled": True}
    created = await http.post("/api/me/promotion-invitations", json=body)
    assert created.status_code == 201, created.text
    invite_id = created.json()["id"]
    assert (await http.post("/api/me/promotion-invitations", json=body)).json()["id"] == invite_id

    act_as("carol")
    received = (await http.get("/api/me/promotion-invitations/received")).json()["items"]
    assert [(item["memory_id"], item["content"]) for item in received] == [
        (str(invited.id), "Shared calibration note")]
    assert (await http.post("/api/me/requests", json={
        "kind": "promotion", "memory_id": str(other.id), "target_scope": "project", "project": "atlas-p",
    })).status_code == 404
    proposed = await http.post("/api/me/requests", json={
        "kind": "promotion", "memory_id": str(invited.id), "target_scope": "project", "project": "atlas-p",
    })
    assert proposed.status_code == 201, proposed.text
    assert proposed.json()["title"] == invited.stub

    act_as("dana")
    assert (await http.get("/api/me/promotion-invitations/received")).json() == {"items": []}
    assert (await http.post("/api/me/requests", json={
        "kind": "promotion", "memory_id": str(invited.id), "target_scope": "project", "project": "atlas-p",
    })).status_code == 404
    act_as("admin", "admin")
    assert (await http.get("/api/me/promotion-invitations/received")).status_code == 403


async def test_owner_revocation_and_disabling_suspend_the_grant(req):
    http, act_as = req["http"], req["act_as"]
    node = await req["seed"]("Private procedure", scope="user", owner="alice", actor="alice")
    await http.patch("/api/me/promotion-sharing", json={"enabled": True})
    invite = (await http.post("/api/me/promotion-invitations", json={
        "memory_id": str(node.id), "recipient": "carol",
    })).json()
    await http.patch("/api/me/promotion-sharing", json={"enabled": False})
    act_as("carol")
    assert (await http.get("/api/me/promotion-invitations/received")).json() == {"items": []}
    assert (await http.post("/api/me/requests", json={
        "kind": "promotion", "memory_id": str(node.id), "target_scope": "project", "project": "atlas-p",
    })).status_code == 404
    act_as("alice")
    await http.patch("/api/me/promotion-sharing", json={"enabled": True})
    assert (await http.delete(f"/api/me/promotion-invitations/{invite['id']}")).status_code == 200
    act_as("carol")
    assert (await http.get("/api/me/promotion-invitations/received")).json() == {"items": []}


async def test_audit_failure_rolls_back_invitation(req, monkeypatch):
    node = await req["seed"]("Private note", scope="user", owner="alice", actor="alice")
    access = Access(Principal("alice", "user", "tenant-privacy"), agents={"alice-agent"},
                    human_projects={"atlas-p"})
    async with req["sessions"]() as db:
        await personal_sharing.set_sharing_enabled(db, access, True)
        await db.commit()

    def broken_audit(session, *, actor_id, tenant_id, event_type, scope, owner_id, memory_id=None, metadata=None):
        session.add(AuditLog(event_type=None, actor_id=actor_id, driver_id=actor_id,
                             scope=scope, owner_id=owner_id, memory_id=memory_id, decision="allowed",
                             tenant_id=tenant_id))

    monkeypatch.setattr(personal_sharing, "stage_event", broken_audit)
    async with req["sessions"]() as db:
        with pytest.raises(Exception):  # noqa: B017 - audit NOT NULL failure
            await personal_sharing.invite_to_propose(db, access, node.id, "carol")
            await db.commit()
        await db.rollback()
    async with req["sessions"]() as db:
        rows = (await db.execute(select(PersonalPromotionInvitation).where(
            PersonalPromotionInvitation.memory_id == node.id))).scalars().all()
    assert rows == []
