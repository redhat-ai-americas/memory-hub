# ruff: noqa: F811 - the shared fixtures are imported from test_admin_privacy_pg
"""Audit & forensics for platform admins against a real PostgreSQL database.

The Admin (moderating project and organizational scopes) must see what
service identities did to shared data, and nothing a person did: not their
personal memories, not their own actions in shared scopes, not their own
agents' actions, not even as a count or on a later page. Also covered:
tenant isolation, redaction of owners and metadata, retention, keyset paging
and sorting, and forensics by service identity and session.

Uses the fixtures of test_admin_privacy_pg.py; skips without the integration
database, like that module.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from memoryhub_core.models.agent_owner import AgentOwner
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.user_prefs import TenantSettings
from sqlalchemy import delete, text

from tests.test_admin_privacy_pg import TENANT, database, env  # noqa: F401 - shared fixtures

OTHER = "tenant-elsewhere"
NOW = datetime.now(UTC)
# Service identities: ingest-bot and indexer (no owner), plus a service an Admin bound to a person.
CLIENTS = [("ingest-bot", "service", TENANT), ("indexer", "service", TENANT), ("owned-svc", "service", TENANT),
           ("alice-agent", "user", TENANT), ("other-bot", "service", OTHER)]


@pytest.fixture
async def audit_env(env):
    sessions = env["sessions"]

    async def clean():
        async with sessions() as db:
            await db.execute(text("DELETE FROM oauth_clients WHERE client_id = ANY(:ids)"),
                             {"ids": [c for c, _, _ in CLIENTS]})
            await db.execute(delete(AgentOwner).where(AgentOwner.tenant_id.in_([TENANT, OTHER])))
            await db.execute(delete(TenantSettings).where(TenantSettings.tenant_id.in_([TENANT, OTHER])))
            await db.execute(delete(AuditLog).where(AuditLog.tenant_id.in_([TENANT, OTHER])))
            await db.commit()

    await clean()
    async with sessions() as db:
        for client_id, kind, tenant in CLIENTS:
            await db.execute(text(
                "INSERT INTO oauth_clients (client_id, client_secret_hash, client_name, identity_type, tenant_id,"
                " default_scopes) VALUES (:c, 'x', :c, :k, :t, '[]')"), {"c": client_id, "k": kind, "t": tenant})
        db.add(AgentOwner(tenant_id=TENANT, client_id="owned-svc", owner="carol"))
        db.add(AgentOwner(tenant_id=TENANT, client_id="alice-agent", owner="alice"))
        await db.commit()
    env["act_as"]("admin", "admin")
    yield env
    await clean()


async def _events(env, *rows):
    """rows: (event_type, actor, scope, minutes_ago, extra kwargs)."""
    async with env["sessions"]() as db:
        for event_type, actor, scope, minutes, extra in rows:
            db.add(AuditLog(event_type=event_type, actor_id=actor, driver_id=extra.pop("driver", actor), scope=scope,
                            owner_id=extra.pop("owner", actor), memory_id=extra.pop("memory_id", None),
                            decision=extra.pop("decision", "allowed"), tenant_id=extra.pop("tenant", TENANT),
                            event_metadata=extra.pop("metadata", None),
                            timestamp=NOW - timedelta(minutes=minutes)))
        await db.commit()


def _e(event_type, actor, scope="project", minutes=1.0, **extra):
    return (event_type, actor, scope, minutes, extra)


async def test_admins_see_service_identities_on_shared_scopes_and_never_people(audit_env):
    http = audit_env["http"]
    await _events(
        audit_env,
        _e("memory.write", "ingest-bot", "project", 10, owner="ingest-bot"),
        _e("memory.read", "indexer", "organizational", 9, owner="alice", metadata={"query": "salary bands",
                                                                                     "delivery": "full"}),
        _e("memory.write", "ingest-bot", "role", 8),            # a scope this Admin does not moderate
        _e("memory.write", "ingest-bot", "user", 7),            # personal
        _e("memory.write", "alice", "project", 6),              # a person
        _e("memory.read", "alice-agent", "project", 5),         # a person's own agent (identity_type user)
        _e("memory.read", "owned-svc", "project", 4),           # a service bound to a person
        _e("memory.read", "ingest-bot", "project", 3, driver="carol"),  # a service acting for a person
        _e("memory.read", "unknown-bot", "project", 2),         # not an identity of this tenant
        _e("memory.write", "other-bot", "project", 1, tenant=OTHER),
        _e("settings.tenant_changed", "admin", "tenant", 0.5),  # the Admin's own action
        _e("settings.tenant_changed", "dosei", "tenant", 0.4),  # another Admin is a person too
    )
    body = (await http.get("/api/admin/audit")).json()
    assert [(i["event_type"], i["actor_id"], i["scope"]) for i in body["items"]] == [
        ("settings.tenant_changed", "admin", "tenant"),
        ("memory.read", "indexer", "organizational"),
        ("memory.write", "ingest-bot", "project"),
    ]
    assert body["total"] == 3 and body["total_capped"] is False
    read = body["items"][1]
    assert read["owner_id"] is None and read["metadata"] == {"delivery": "full"}  # owner alice and search text hidden
    assert body["items"][2]["owner_id"] == "ingest-bot"
    assert set(body["scopes"]) == {"project", "organizational"}

    # Filtering by a person, their agent, or another tenant's bot finds nothing at all.
    for actor in ("alice", "alice-agent", "owned-svc", "carol", "other-bot", "dosei"):
        found = (await http.get("/api/admin/audit", params={"actor": actor})).json()
        assert (found["items"], found["total"]) == ([], 0), actor
    assert (await http.get("/api/admin/audit", params={"scope": "user"})).status_code == 422
    actors = (await http.get("/api/admin/audit/actors")).json()["items"]
    assert [a["id"] for a in actors] == ["indexer", "ingest-bot"]


async def test_people_cannot_read_the_tenant_log(audit_env):
    http, act_as = audit_env["http"], audit_env["act_as"]
    act_as("alice")
    for path in ("/api/admin/audit", "/api/admin/audit/actors", "/api/admin/audit/forensics?actor=ingest-bot"):
        assert (await http.get(path)).status_code == 403, path


async def test_filters_sorting_and_keyset_paging_cover_every_visible_event_once(audit_env):
    http = audit_env["http"]
    rows = [_e("memory.read" if i % 3 else "memory.write", "ingest-bot" if i % 2 else "indexer", "project",
               minutes=60 - i, decision="denied" if i % 5 == 0 else "allowed") for i in range(45)]
    # Interleave hidden rows so a page boundary can never count them.
    rows += [_e("memory.read", "alice", "project", minutes=60 - i - 0.5) for i in range(45)]
    await _events(audit_env, *rows)

    def collect(params):
        async def run():
            seen, cursor = [], None
            while True:
                page = (await http.get("/api/admin/audit", params={**params, "per_page": 10,
                                                                    **({"cursor": cursor} if cursor else {})})).json()
                seen += page["items"]
                cursor = page["next_cursor"]
                if not cursor:
                    return seen, page["total"]
        return run()

    newest, total = await collect({})
    assert total == 45 and len(newest) == 45 and len({i["id"] for i in newest}) == 45
    assert [i["timestamp"] for i in newest] == sorted((i["timestamp"] for i in newest), reverse=True)
    oldest, _ = await collect({"sort": "oldest"})
    assert [i["id"] for i in oldest] == [i["id"] for i in reversed(newest)]

    denied, total = await collect({"decision": "denied"})
    assert total == 9 and {i["decision"] for i in denied} == {"denied"}
    writes, total = await collect({"event_type": ["memory.write"], "actor": "indexer"})
    assert {(i["event_type"], i["actor_id"]) for i in writes} == {("memory.write", "indexer")}
    assert total == len(writes)
    assert (await http.get("/api/admin/audit", params={"cursor": "not-a-cursor"})).status_code == 422


async def test_the_window_is_capped_by_the_tenants_audit_retention(audit_env):
    http, sessions = audit_env["http"], audit_env["sessions"]
    await _events(audit_env, _e("memory.write", "ingest-bot", minutes=60 * 24 * 3),
                  _e("memory.write", "ingest-bot", minutes=60 * 24 * 20))
    assert (await http.get("/api/admin/audit", params={"days": 30})).json()["total"] == 2
    async with sessions() as db:
        db.add(TenantSettings(tenant_id=TENANT, values={"audit": {"retention": {"summary_days": 7}}}))
        await db.commit()
    body = (await http.get("/api/admin/audit", params={"days": 30})).json()
    assert (body["total"], body["days"], body["retention_days"]) == (1, 7, 7)


async def test_forensics_shows_what_a_service_identity_was_served_and_read_by_session(audit_env):
    http, seed = audit_env["http"], audit_env["seed"]
    shared = await seed("Atlas deploys on Fridays", scope="project", owner="ingest-bot", actor="ingest-bot")
    org = await seed("Use the staging cluster for load tests", scope="organizational", owner="ingest-bot",
                     actor="ingest-bot")
    personal = await seed("Alice's private note", scope="user", owner="alice", actor="alice")
    q1, q2 = str(uuid.uuid4()), str(uuid.uuid4())
    await _events(
        audit_env,
        _e("session.registered", "indexer", "session", 50, metadata={"session_id": "s-1", "auth_method": "api_key"}),
        _e("memory.served", "indexer", "project", 45, memory_id=shared.id, metadata={"query_id": q1, "rank": 1,
                                                                                     "delivery": "stub"}),
        _e("memory.served", "indexer", "organizational", 45, memory_id=org.id, metadata={"query_id": q1, "rank": 2,
                                                                                         "delivery": "full"}),
        _e("memory.served", "indexer", "user", 45, memory_id=personal.id, metadata={"query_id": q1, "rank": 3}),
        _e("memory.read", "indexer", "project", 44, memory_id=shared.id),
        _e("session.registered", "indexer", "session", 20, metadata={"session_id": "s-2"}),
        _e("memory.served", "indexer", "project", 15, memory_id=shared.id, metadata={"query_id": q2, "rank": 1}),
        _e("memory.write", "indexer", "project", 10, decision="denied", metadata={"reason": "free text"}),
        _e("memory.served", "indexer", "project", 120, memory_id=shared.id),  # outside the window
    )
    start = (NOW - timedelta(minutes=60)).isoformat()
    body = (await http.get("/api/admin/audit/forensics",
                           params={"actor": "indexer", "from": start, "to": NOW.isoformat()})).json()
    assert [s["session_id"] for s in body["sessions"]] == ["s-1", "s-2"]
    assert [(c["query_id"], c["session_id"]) for c in body["calls"]] == [(q1, "s-1"), (q2, "s-2")]
    first = body["calls"][0]["served"]
    assert [(s["memory"]["id"], s["metadata"]["rank"], s["metadata"]["delivery"]) for s in first] == [
        (str(shared.id), 1, "stub"), (str(org.id), 2, "full")]  # the personal memory is not there, not even its ID
    assert first[0]["memory"]["stub"].startswith("Atlas deploys on Fridays")
    assert [r["memory"]["id"] for r in body["reads"]] == [str(shared.id)]
    assert [(e["event_type"], e["decision"], e["metadata"]) for e in body["events"]] == [
        ("memory.write", "denied", {})]
    assert str(personal.id) not in str(body)


@pytest.mark.parametrize("actor", ["alice", "alice-agent", "owned-svc", "other-bot", "nobody"])
async def test_forensics_never_covers_a_person_their_agents_or_another_tenant(audit_env, actor):
    await _events(audit_env, _e("memory.served", actor, "project", 5, tenant=OTHER if actor == "other-bot" else TENANT))
    response = await audit_env["http"].get("/api/admin/audit/forensics", params={"actor": actor})
    assert response.status_code == 404


async def test_forensics_windows_must_be_bounded(audit_env):
    http = audit_env["http"]
    start = (NOW - timedelta(days=8)).isoformat()
    assert (await http.get("/api/admin/audit/forensics",
                           params={"actor": "indexer", "from": start})).status_code == 422
    assert (await http.get("/api/admin/audit/forensics",
                           params={"actor": "indexer", "from": "2026-11-30T10:00:00"})).status_code == 422
