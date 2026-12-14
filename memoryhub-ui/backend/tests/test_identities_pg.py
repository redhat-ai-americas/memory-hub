# ruff: noqa: F811 - the shared fixtures are imported from test_admin_privacy_pg
"""Agents, identities and API keys against a real PostgreSQL database.

The auth service is replaced by ``FakeAuth``, which answers its admin API
from memory and reads owner bindings from the shared table, as the real
service does. Covers what an Admin and a person see of an identity (#667,
and the owner's name staying in the auth service per #738), owner
assignment and linking through the one owner binding (including two at
once), stand-alone keys, and that every change is audited.

Fixtures from test_admin_privacy_pg.py: alice owns alice-agent (user
agent); svc-bot is a service client; orphan-bot has no owner.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from memoryhub_core.authorization.human import Access, Principal
from memoryhub_core.exceptions import IdentityConflictError
from memoryhub_core.models.agent_owner import AgentOwner
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.human_identity import HumanIdentity
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.role import RoleAssignment
from memoryhub_core.queries.identities import load_human_grants
from memoryhub_core.services import identities as identity_service
from memoryhub_core.services import identity_roles as role_service
from sqlalchemy import delete, select, text

from src.config import get_settings
from src.identity_views import identity_view
from src.main import app
from tests.test_admin_privacy_pg import TENANT, database, env  # noqa: F401 - shared fixtures

PEOPLE = "alice,bob,carol,dana"
ADMIN = Access(principal=Principal("admin", "admin", TENANT))
ADMIN2 = Access(principal=Principal("admin2", "admin", TENANT))
NOW = datetime.now(UTC)


def test_admin_cannot_infer_personal_agent_status_from_revocation():
    view = identity_view(ADMIN, {
        "client_id": "alice-agent", "identity_type": "user", "owner": "alice",
        "active": False, "created_at": NOW.isoformat(),
    })
    assert view["status"] is None
    assert view["active"] is None


class FakeAuth:
    """The auth service admin API, enough for these routes."""

    def __init__(self, sessions):
        self.sessions = sessions
        created = (NOW - timedelta(days=90)).isoformat()
        self.clients = {
            "alice-agent": {"identity_type": "user", "last_used_at": NOW.isoformat(), "created_at": created},
            "svc-bot": {"identity_type": "service", "last_used_at": (NOW - timedelta(days=45)).isoformat(),
                        "created_at": created},
            "orphan-bot": {"identity_type": "user", "last_used_at": None, "created_at": created},
        }
        self.keys = {}
        self.calls = []

    async def owners(self):
        async with self.sessions() as db:
            rows = await db.execute(
                select(AgentOwner.client_id, AgentOwner.owner).where(AgentOwner.tenant_id == TENANT))
            return dict(rows.all())

    def _client(self, cid, owners):
        data = self.clients[cid]
        return {"client_id": cid, "client_name": cid, "tenant_id": TENANT, "default_scopes": ["memory:read"],
                "active": data.get("active", True), "updated_at": data["created_at"], "owner": owners.get(cid),
                **{k: v for k, v in data.items() if k != "active"}}

    async def __call__(self, settings, method, path, json_body=None, tenant_id=None, owner=None):
        self.calls.append((method, path, owner))
        owners = await self.owners()
        visible = [cid for cid in self.clients if owner is None or owners.get(cid) == owner]
        parts = path.strip("/").split("/")
        if path == "/admin/clients":
            return _json([self._client(cid, owners) for cid in visible])
        if path.startswith("/admin/service-keys?"):
            assert tenant_id == TENANT
            keys = [
                {**{k: v for k, v in key.items() if k != "api_key"},
                 "client_name": self.clients[key["client_id"]].get("client_name", key["client_id"]),
                 "client_active": True}
                for key in self.keys.values()
                if self.clients[key["client_id"]]["identity_type"] == "service"
            ]
            return _json({"items": keys, "total": len(keys), "limit": 50, "offset": 0})
        if path == "/admin/verify-api-key":
            found = [k for k in self.keys.values() if k["api_key"] == json_body["api_key"]]
            if not found:
                raise HTTPException(status_code=404, detail="No active client in this tenant holds that key")
            return _json({"client_id": found[0]["client_id"], "identity_type": "user"})
        cid = parts[2]
        if cid not in visible:
            raise HTTPException(status_code=404, detail="Client not found")
        if len(parts) == 3 and method == "GET":
            return _json(self._client(cid, owners))
        if len(parts) == 3 and method == "PATCH":
            self.clients[cid].update({k: v for k, v in json_body.items() if k == "active"})
            return _json(self._client(cid, owners))
        if parts[3] == "keys" and method == "GET":
            return _json([{k: v for k, v in key.items() if k != "api_key"} for key in self.keys.values()
                          if key["client_id"] == cid])
        if parts[3] == "keys" and len(parts) == 4:
            kid = f"k{len(self.keys) + 1}"
            self.keys[kid] = {"id": kid, "client_id": cid, "prefix": f"mh-key-{kid}", "label": json_body["label"],
                              "created_by": json_body["created_by"], "created_at": NOW.isoformat(),
                              "last_used_at": NOW.isoformat(), "revoked_at": None, "revoked_by": None,
                              "api_key": f"secret-{kid}"}
            return _json(self.keys[kid])
        key = self.keys[parts[4]]
        key["revoked_at"] = NOW.isoformat()
        key["revoked_by"] = json_body["revoked_by"]
        return _json({k: v for k, v in key.items() if k != "api_key"})


def _json(payload):
    response = MagicMock()
    response.json.return_value = payload
    return response


@pytest.fixture
async def auth(env):
    async with env["sessions"]() as db:
        await db.execute(delete(RoleAssignment).where(RoleAssignment.tenant_id == TENANT))
        await db.execute(delete(AgentOwner).where(AgentOwner.tenant_id == TENANT))
        db.add(AgentOwner(tenant_id=TENANT, client_id="alice-agent", owner="alice"))
        db.add(AgentOwner(tenant_id=TENANT, client_id="svc-bot", owner="admin"))
        # Append-only RLS makes DELETE a no-op; isolate each case explicitly.
        await db.execute(text("TRUNCATE audit_log"))
        await db.commit()
    base = app.dependency_overrides[get_settings]()
    app.dependency_overrides[get_settings] = lambda: base.model_copy(
        update={"ui_allowed_users": PEOPLE, "ui_admin_users": "admin,admin2"})
    fake = FakeAuth(env["sessions"])
    with patch("src.routes._admin_request", new=fake):
        yield {**env, "fake": fake}


async def _events(env, *types):
    async with env["sessions"]() as db:
        rows = await db.execute(select(AuditLog).where(AuditLog.tenant_id == TENANT, AuditLog.event_type.in_(types))
                                .order_by(AuditLog.id))
        return rows.scalars().all()


async def _audit(env, actor, event_type, decision="allowed"):
    async with env["sessions"]() as db:
        db.add(AuditLog(event_type=event_type, actor_id=actor, driver_id=actor, scope="project", owner_id="alice",
                        decision=decision, tenant_id=TENANT, timestamp=datetime.now(UTC) - timedelta(minutes=5)))
        await db.commit()


async def test_agent_role_grants_are_tenant_scoped_audited_and_admin_only(auth):
    http, act_as = auth["http"], auth["act_as"]
    async with auth["sessions"]() as db:
        await db.execute(delete(RoleAssignment).where(RoleAssignment.tenant_id == TENANT,
            RoleAssignment.user_id == "alice-agent"))
        await db.execute(delete(RoleAssignment).where(RoleAssignment.tenant_id == "another-tenant",
            RoleAssignment.user_id == "alice-agent", RoleAssignment.role_name == "secret"))
        db.add(RoleAssignment(tenant_id="another-tenant", user_id="alice-agent", role_name="secret",
                              assigned_by="other-admin"))
        await db.commit()
    act_as("admin", "admin")
    added = await http.put("/api/identities/alice-agent/roles/researcher")
    assert added.status_code == 200, added.text
    assert added.json() == {"changed": True, "items": ["researcher"]}
    assert (await http.put("/api/identities/alice-agent/roles/researcher")).json()["changed"] is False
    directory = (await http.get("/api/roles")).json()
    assert "secret" not in directory["items"]
    assert next(role["members"] for role in directory["roles"] if role["name"] == "researcher") >= 1
    async with auth["sessions"]() as db:
        db.add(RoleAssignment(tenant_id=TENANT, user_id="alice", role_name="analyst", assigned_by="admin"))
        await db.commit()
    people = (await http.get("/api/roles", params=[("subject", "alice"), ("subject", "bob")])).json()
    assert people["subject_roles"] == {"alice": ["analyst"], "bob": []}
    assert "secret" not in people["subject_roles"]["alice"]
    listed = {item["client_id"]: item for item in (await http.get("/api/identities")).json()["items"]}
    assert listed["alice-agent"]["roles"] == ["researcher"]
    assert "secret" not in listed["alice-agent"]["roles"]
    assert (await http.get("/api/identities/alice-agent")).json()["roles"] == ["researcher"]
    act_as("alice")
    assert (await http.get("/api/roles")).json()["roles"] == []
    assert (await http.get("/api/roles", params={"subject": "bob"})).status_code == 403
    assert (await http.get("/api/identities")).json()["items"][0]["roles"] == ["researcher"]
    assert (await http.get("/api/identities/alice-agent/roles")).json()["items"] == ["researcher"]
    assert (await http.put("/api/identities/alice-agent/roles/other")).status_code == 403
    assert (await http.get("/api/identities/svc-bot/roles")).status_code == 404
    act_as("admin", "admin")
    removed = await http.delete("/api/identities/alice-agent/roles/researcher")
    assert removed.status_code == 200 and removed.json() == {"changed": True, "items": []}
    assert [e.event_type for e in await _events(auth, "identity.role_assigned", "identity.role_revoked")] == [
        "identity.role_assigned", "identity.role_revoked"]


async def test_role_directory_counts_only_current_undeleted_memories_in_tenant(auth):
    http, act_as = auth["http"], auth["act_as"]
    async with auth["sessions"]() as db:
        db.add(RoleAssignment(tenant_id=TENANT, user_id="svc-bot", role_name="researcher", assigned_by="admin"))
        for tenant, current, deleted in (
            (TENANT, True, False), (TENANT, False, False), (TENANT, True, True),
            ("other-tenant", True, False),
        ):
            db.add(MemoryNode(
                logical_id=uuid.uuid4(), content="Role note", stub="Role note", scope="role",
                scope_id="researcher", owner_id="svc-bot", tenant_id=tenant,
                is_current=current, deleted_at=NOW if deleted else None, weight=0.7,
            ))
        await db.commit()
    act_as("admin", "admin")
    roles = (await http.get("/api/roles")).json()["roles"]
    researcher = next(role for role in roles if role["name"] == "researcher")
    assert researcher == {"name": "researcher", "members": 1, "memories": 1}


async def test_failed_role_audit_rolls_back_the_grant(auth, monkeypatch):
    def broken_audit(session, **kwargs):
        session.add(AuditLog(event_type=None, actor_id="admin", driver_id="admin", scope="identity",
                             owner_id="admin", decision="allowed", tenant_id=TENANT))

    monkeypatch.setattr(role_service, "stage_event", broken_audit)
    async with auth["sessions"]() as db:
        with pytest.raises(Exception):
            await role_service.assign(db, ADMIN, subject_id="svc-bot", subject_kind="client",
                                      role="audit_failure", owner="admin")
            await db.commit()
        await db.rollback()
    async with auth["sessions"]() as db:
        assert await role_service.queries.grant_row(db, TENANT, "svc-bot", "audit_failure") is None


async def test_admin_identity_list_exposes_only_the_approved_directory_metadata(auth):
    http, act_as = auth["http"], auth["act_as"]
    for actor, event, decision in (("svc-bot", "memory.search", "allowed"), ("svc-bot", "memory.write", "allowed"),
                                   ("svc-bot", "memory.read", "denied"), ("alice-agent", "memory.search", "allowed")):
        await _audit(auth, actor, event, decision)
    act_as("admin", "admin")
    items = {i["client_id"]: i for i in (await http.get("/api/identities")).json()["items"]}
    assert (items["svc-bot"]["status"], items["svc-bot"]["last_call"] is not None) == ("stale", True)
    assert (items["alice-agent"]["last_call"], items["alice-agent"]["status"], items["alice-agent"]["acts_for"]) == (
        NOW.isoformat(), "active", "alice")
    assert (items["orphan-bot"]["acts_for"], items["orphan-bot"]["status"]) == (None, "stale")
    allowed = {"client_id", "name", "identity_type", "acts_for", "last_call", "status", "roles"}
    assert all(set(item) == allowed for item in items.values())
    clients = (await http.get("/api/clients")).json()
    assert all("owner" not in c for c in clients)
    assert {c["client_id"]: c["last_used_at"] is not None for c in clients}["alice-agent"] is False
    assert next(c for c in clients if c["client_id"] == "alice-agent")["active"] is None
    service_detail = (await http.get("/api/identities/svc-bot")).json()
    assert set(service_detail) == allowed
    assert service_detail["last_call"] == (NOW - timedelta(days=45)).isoformat()
    detail = (await http.get("/api/identities/alice-agent")).json()
    assert set(detail) == {"client_id", "name", "identity_type", "acts_for", "last_call", "status", "roles"}
    assert detail["last_call"] == NOW.isoformat()
    stale = (await http.get("/api/identities", params={"status": "stale"})).json()["items"]
    assert [i["client_id"] for i in stale] == ["svc-bot", "orphan-bot"]

    act_as("alice")
    mine = (await http.get("/api/identities")).json()["items"]
    assert [(i["client_id"], i["status"], i["owned"]) for i in mine] == [("alice-agent", "active", True)]
    assert (await http.get("/api/identities/alice-agent")).json()["activity_24h"]["searches"] == 1
    assert (await http.get("/api/identities/svc-bot")).status_code == 404


async def test_an_admin_assigns_changes_and_clears_the_owner(auth):
    http, act_as = auth["http"], auth["act_as"]
    act_as("admin", "admin")
    assigned = await http.put("/api/identities/orphan-bot/owner", json={"owner": "carol"})
    assert assigned.status_code == 200 and assigned.json()["bound"] is True
    async with auth["sessions"]() as db:
        carol = await load_human_grants(db, Access(principal=Principal("carol", "user", TENANT)))
    assert "orphan-bot" in carol.agents  # takes effect on carol's next request
    assert (await http.put("/api/identities/orphan-bot/owner", json={"owner": "dana"})).status_code == 200
    assert (await http.put("/api/identities/orphan-bot/owner", json={"owner": None})).json()["bound"] is False
    events = await _events(auth, "identity.owner_changed")
    assert [(e.actor_id, e.event_metadata["previous_owner"], e.event_metadata["owner"]) for e in events] == [
        ("admin", None, "carol"), ("admin", "carol", "dana"), ("admin", "dana", None)]
    async with auth["sessions"]() as db:
        assert (await db.execute(select(AgentOwner).where(AgentOwner.client_id == "orphan-bot"))).first() is None

    assert (await http.put("/api/identities/orphan-bot/owner", json={"owner": "mallory"})).status_code == 409
    assert (await http.put("/api/identities/no-such-bot/owner", json={"owner": "carol"})).status_code == 404
    act_as("alice")
    assert (await http.put("/api/identities/alice-agent/owner", json={"owner": "carol"})).status_code == 403


async def test_a_person_links_an_unowned_agent_by_showing_its_key(auth):
    http, act_as = auth["http"], auth["act_as"]
    auth["fake"].keys["k9"] = {"id": "k9", "client_id": "orphan-bot", "prefix": "mh-key-k9", "label": "old",
                               "created_by": "ops", "created_at": NOW.isoformat(), "last_used_at": None,
                               "revoked_at": None, "api_key": "secret-orphan"}
    act_as("dana")
    assert (await http.post("/api/identities/link", json={"api_key": "wrong"})).status_code == 404
    linked = await http.post("/api/identities/link", json={"api_key": "secret-orphan"})
    assert linked.status_code == 200, linked.text
    assert (linked.json()["client_id"], linked.json()["owned"]) == ("orphan-bot", True)
    act_as("carol")
    assert (await http.post("/api/identities/link", json={"api_key": "secret-orphan"})).status_code == 409
    act_as("admin", "admin")
    assert (await http.post("/api/identities/link", json={"api_key": "secret-orphan"})).status_code == 403
    assert [(e.actor_id, e.owner_id) for e in await _events(auth, "identity.linked")] == [("dana", "dana")]


async def test_two_owner_changes_at_once_leave_one_binding(auth):
    async def link(name):
        async with auth["sessions"]() as db:
            try:
                await identity_service.link_identity(db, Access(principal=Principal(name, "user", TENANT)),
                                                     client_id="orphan-bot", people=set(PEOPLE.split(",")))
                await asyncio.sleep(0.1)
                await db.commit()
                return "linked"
            except IdentityConflictError:
                await db.rollback()
                return "conflict"

    assert sorted(await asyncio.gather(link("carol"), link("dana"))) == ["conflict", "linked"]

    async def assign(admin, owner):
        async with auth["sessions"]() as db:
            await identity_service.assign_owner(db, admin, client_id="svc-bot", owner=owner,
                                                people=set(PEOPLE.split(",")))
            await asyncio.sleep(0.1)  # hold the binding's row lock
            await db.commit()

    await asyncio.gather(assign(ADMIN, "bob"), assign(ADMIN2, "carol"))
    async with auth["sessions"]() as db:
        bindings = (await db.execute(select(AgentOwner).where(AgentOwner.client_id == "svc-bot"))).scalars().all()
    events = await _events(auth, "identity.owner_changed")
    assert len(bindings) == 1 and bindings[0].owner == events[-1].event_metadata["owner"]
    assert events[-1].event_metadata["previous_owner"] == events[0].event_metadata["owner"]


async def test_rbac_owner_assignment_uses_verified_people_in_the_tenant(auth):
    username = f"verified-{uuid.uuid4().hex[:12]}"
    blocked = f"blocked-{uuid.uuid4().hex[:12]}"
    other = f"other-{uuid.uuid4().hex[:12]}"
    async with auth["sessions"]() as db:
        for tenant, name, disabled in ((TENANT, username, None), (TENANT, blocked, NOW),
                                       ("another-tenant", other, None)):
            db.add(HumanIdentity(tenant_id=tenant, issuer="test", subject=name,
                                 username=name, disabled_at=disabled))
        await db.commit()
    current = app.dependency_overrides[get_settings]()
    app.dependency_overrides[get_settings] = lambda: current.model_copy(
        update={"ui_role_source": "openshift-rbac", "ui_allowed_users": "", "ui_admin_users": ""})
    auth["act_as"]("admin", "admin")
    http = auth["http"]
    for unknown in (blocked, other, "never-verified"):
        refused = await http.put("/api/identities/orphan-bot/owner", json={"owner": unknown})
        assert refused.status_code == 409
    assigned = await http.put("/api/identities/orphan-bot/owner", json={"owner": username})
    assert assigned.status_code == 200 and assigned.json()["bound"] is True
    async with auth["sessions"]() as db:
        owners = await db.execute(select(AgentOwner.owner).where(
            AgentOwner.tenant_id == TENANT, AgentOwner.client_id == "orphan-bot"))
        assert owners.scalar_one() == username


async def test_stand_alone_keys(auth):
    http, act_as = auth["http"], auth["act_as"]
    act_as("alice")
    issued = await http.post("/api/clients/alice-agent/keys", json={"label": "laptop", "expires_in_days": 30})
    assert issued.status_code == 201 and issued.json()["api_key"] == "secret-k1"
    keys = (await http.get("/api/clients/alice-agent/keys")).json()["items"]
    assert [(k["id"], k["last_used_at"] is not None) for k in keys] == [("k1", True)]
    act_as("carol")
    assert (await http.get("/api/clients/alice-agent/keys")).status_code == 404
    act_as("admin", "admin")
    seen = (await http.get("/api/clients/alice-agent/keys")).json()["items"]
    assert [(k["id"], k["last_used_at"]) for k in seen] == [("k1", None)]  # a user agent's use is hidden
    assert (await http.post("/api/clients/alice-agent/keys", json={"label": "x"})).status_code == 404
    revoked = await http.post("/api/clients/alice-agent/keys/k1/revoke")
    assert revoked.status_code == 200 and revoked.json()["revoked_at"] is not None
    assert revoked.json()["revoked_by"] == "admin"  # the Admin's own action
    events = await _events(auth, "identity.key_issued", "identity.key_revoked")
    assert [(e.event_type, e.actor_id, e.owner_id, e.event_metadata["prefix"]) for e in events] == [
        ("identity.key_issued", "alice", "alice", "mh-key-k1"), ("identity.key_revoked", "admin", "alice", "mh-key-k1")]


async def test_key_response_reflects_auth_commit_when_core_projection_fails(auth):
    http, act_as = auth["http"], auth["act_as"]
    act_as("alice")
    with patch("src.identities_adapter.identity_service.record_identity_event",
               side_effect=RuntimeError("Core audit unavailable")):
        issued = await http.post("/api/clients/alice-agent/keys", json={"label": "laptop"})
    assert issued.status_code == 201 and issued.json()["api_key"] == "secret-k1"
    assert issued.headers["X-Identity-Audit-Projection"] == "failed"
    assert "k1" in auth["fake"].keys

    with patch("src.identities_adapter.identity_service.record_identity_event",
               side_effect=RuntimeError("Core audit unavailable")):
        revoked = await http.post("/api/clients/alice-agent/keys/k1/revoke")
    assert revoked.status_code == 200 and revoked.json()["revoked_at"] is not None
    assert revoked.headers["X-Identity-Audit-Projection"] == "failed"
    assert auth["fake"].keys["k1"]["revoked_at"] is not None


async def test_an_admin_never_learns_a_user_agents_owner_from_its_keys(auth):
    """#667/#738: key history of a user agent does not name its person to an Admin."""
    http, act_as = auth["http"], auth["act_as"]
    act_as("alice")
    assert (await http.post("/api/clients/alice-agent/keys", json={"label": "laptop"})).status_code == 201
    assert (await http.post("/api/clients/alice-agent/keys", json={"label": "ci"})).status_code == 201
    assert (await http.post("/api/clients/alice-agent/keys/k2/revoke")).json()["revoked_by"] == "alice"
    act_as("admin", "admin")
    seen = {k["id"]: k for k in (await http.get("/api/clients/alice-agent/keys")).json()["items"]}
    assert [(k["created_by"], k["revoked_by"], k["last_used_at"]) for k in seen.values()] == [
        (None, None, None), (None, None, None)]
    revoked = (await http.post("/api/clients/alice-agent/keys/k1/revoke")).json()
    assert (revoked["created_by"], revoked["revoked_by"]) == (None, "admin")
    # The owner still sees the full history, and an Admin sees a service identity's in full.
    act_as("alice")
    mine = {k["id"]: k for k in (await http.get("/api/clients/alice-agent/keys")).json()["items"]}
    assert (mine["k1"]["created_by"], mine["k1"]["revoked_by"], mine["k2"]["revoked_by"]) == ("alice", "admin", "alice")
    auth["fake"].keys["k9"] = {"id": "k9", "client_id": "svc-bot", "prefix": "mh-key-k9", "label": "cluster",
                               "created_by": "admin", "created_at": NOW.isoformat(), "last_used_at": NOW.isoformat(),
                               "revoked_at": None, "revoked_by": None, "api_key": "secret-k9"}
    act_as("admin", "admin")
    service = (await http.get("/api/clients/svc-bot/keys")).json()["items"]
    assert [(k["created_by"], k["last_used_at"] is not None) for k in service] == [("admin", True)]


async def test_service_key_directory_excludes_personal_agents_before_counting(auth):
    http, act_as = auth["http"], auth["act_as"]
    auth["fake"].keys["personal"] = {
        "id": "personal", "client_id": "alice-agent", "prefix": "mh-key-p", "label": "laptop",
        "created_by": "alice", "created_at": NOW.isoformat(), "last_used_at": NOW.isoformat(),
        "revoked_at": None, "revoked_by": None, "api_key": "secret-personal",
    }
    auth["fake"].keys["service"] = {
        "id": "service", "client_id": "svc-bot", "prefix": "mh-key-s", "label": "runner",
        "created_by": "bob", "created_at": NOW.isoformat(), "last_used_at": NOW.isoformat(),
        "revoked_at": None, "revoked_by": None, "api_key": "secret-service",
    }
    act_as("admin", "admin")
    response = await http.get("/api/clients/service-keys")
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["total"] == 1 and [key["id"] for key in page["items"]] == ["service"]
    assert page["items"][0]["created_by"] is None
    assert "api_key" not in page["items"][0]
    act_as("alice")
    assert (await http.get("/api/clients/service-keys")).status_code == 403


async def test_suspending_and_resuming_an_identity_is_audited(auth):
    http, act_as = auth["http"], auth["act_as"]
    act_as("admin", "admin")
    assert (await http.patch("/api/clients/svc-bot", json={"active": False})).json()["status"] == "revoked"
    assert (await http.patch("/api/clients/svc-bot", json={"active": True})).status_code == 200
    assert (await http.patch("/api/clients/svc-bot", json={"client_name": "renamed"})).status_code == 200
    events = await _events(auth, "identity.suspended", "identity.resumed")
    assert [(e.event_type, e.actor_id, e.event_metadata["client_id"]) for e in events] == [
        ("identity.suspended", "admin", "svc-bot"), ("identity.resumed", "admin", "svc-bot")]
