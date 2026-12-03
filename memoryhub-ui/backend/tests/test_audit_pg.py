# ruff: noqa: F811 - the shared fixtures are imported from test_admin_privacy_pg
"""Audit read models (C1) against a real PostgreSQL database.

Covers the one definition of agent usage, who may see an access log, the
usage summary per role, "who read my memories", my activity (including
others' actions on my requests and nothing else of theirs), dashboard reads,
denied MCP events that survive a rollback, and ``memory.served`` rows.

Uses the fixtures of test_admin_privacy_pg.py (project atlas-p: alice and
carol members, bob project admin; alice owns alice-agent). Skips without the
integration database, like that module.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from memoryhub_core.models.audit import AuditLog
from memoryhub_core.services.audit import record_event, record_served
from sqlalchemy import select, text

from tests.test_admin_privacy_pg import TENANT, database, env  # noqa: F401 - shared fixtures


async def _audit(env, event_type, actor, memory_id=None, *, minutes_ago=0.0, owner="alice", decision="allowed",
                 **metadata):
    async with env["sessions"]() as db:
        db.add(AuditLog(event_type=event_type, actor_id=actor, driver_id=actor, scope="project", owner_id=owner,
                        memory_id=memory_id, decision=decision, tenant_id=TENANT, event_metadata=metadata or None,
                        timestamp=datetime.now(UTC) - timedelta(minutes=minutes_ago)))
        await db.commit()


async def _rows(env, **where):
    async with env["sessions"]() as db:
        stmt = select(AuditLog).where(AuditLog.tenant_id == TENANT)
        for key, value in where.items():
            stmt = stmt.where(getattr(AuditLog, key) == value)
        return (await db.execute(stmt.order_by(AuditLog.id))).scalars().all()


async def test_usage_has_one_definition_across_versions(env):
    http = env["http"]
    used = await env["seed"]("Gripper limit is 11 Nm")
    skipped = await env["seed"]("Calibrate weekly")
    full = await env["seed"]("Stop at 12 Nm", weight=0.9)
    late = await env["seed"]("Torque table lives in the wiki")
    # Agent bot-1 is served four memories; it reads one within the window and one too late.
    await _audit(env, "memory.served", "bot-1", used.id, minutes_ago=50, delivery="stub")
    await _audit(env, "memory.read", "bot-1", used.id, minutes_ago=40)
    await _audit(env, "memory.served", "bot-1", skipped.id, minutes_ago=50, delivery="stub")
    await _audit(env, "memory.served", "bot-1", full.id, minutes_ago=50, delivery="full")
    await _audit(env, "memory.served", "bot-1", late.id, minutes_ago=50, delivery="stub")
    await _audit(env, "memory.read", "bot-1", late.id, minutes_ago=5)
    # A read by a different agent does not make bot-1's serving "used".
    await _audit(env, "memory.read", "bot-2", skipped.id, minutes_ago=45)

    newer = await env["new_version"](used.id, "Gripper limit is 11.5 Nm")
    body = (await http.get(f"/api/memory/{newer.id}/usage")).json()
    assert (body["served"], body["used"], body["skipped"], body["full"], body["use_rate"]) == (1, 1, 0, 0, 1.0)
    body = (await http.get(f"/api/memory/{skipped.id}/usage")).json()
    assert (body["used"], body["skipped"], body["reads"]) == (0, 1, 1)
    body = (await http.get(f"/api/memory/{full.id}/usage")).json()
    assert (body["full"], body["skipped"], body["use_rate"], body["full_text"]) == (1, 0, None, True)
    body = (await http.get(f"/api/memory/{late.id}/usage")).json()
    assert (body["used"], body["skipped"]) == (0, 1)

    summary = (await http.get("/api/usage/summary")).json()
    assert (summary["served"], summary["used"], summary["skipped"], summary["full"]) == (4, 1, 2, 1)
    assert summary["memories_served"] == 4 and summary["use_rate"] == round(1 / 3, 3)
    assert {item["id"] for item in summary["skipped_most"]} == {str(skipped.id), str(late.id)}


async def test_access_log_is_for_the_author_and_project_admins(env):
    http, act_as = env["http"], env["act_as"]
    note = await env["seed"]("Atlas deploys on Fridays")
    await _audit(env, "memory.read", "carol", note.id)
    await _audit(env, "memory.read", "dana", note.id, minutes_ago=31 * 24 * 60)
    act_as("alice")
    log = await http.get(f"/api/memory/{note.id}/access-log")
    assert log.status_code == 200
    assert [e["actor_id"] for e in log.json()["items"]] == ["carol"]
    assert log.json()["total"] == 1 and log.json()["days"] == 30
    longer = await http.get(f"/api/memory/{note.id}/access-log", params={"days": 90})
    assert [e["actor_id"] for e in longer.json()["items"]] == ["dana", "carol"]
    assert longer.json()["total"] == 2 and longer.json()["days"] == 90
    act_as("bob")
    assert (await http.get(f"/api/memory/{note.id}/access-log")).status_code == 200
    act_as("carol")
    assert (await http.get(f"/api/memory/{note.id}/access-log")).status_code == 403
    assert (await http.get(f"/api/memory/{note.id}/usage")).status_code == 200
    act_as("admin", "admin")
    assert (await http.get(f"/api/memory/{note.id}/access-log")).status_code == 403
    assert (await http.get(f"/api/memory/{note.id}/usage")).status_code == 403
    act_as("dana")
    assert (await http.get(f"/api/memory/{note.id}/access-log")).status_code == 404
    assert (await http.get(f"/api/memory/{note.id}/usage")).status_code == 404


async def test_admin_usage_summary_leaves_out_personal_memories(env):
    http, act_as = env["http"], env["act_as"]
    personal = await env["seed"]("Alice prefers metric units", scope="user", owner="alice", actor="alice")
    shared = await env["seed"]("Atlas deploys on Fridays")
    await _audit(env, "memory.served", "alice-agent", personal.id, delivery="stub", owner="alice")
    await _audit(env, "memory.served", "bot-1", shared.id, delivery="stub")
    act_as("admin", "admin")
    summary = (await http.get("/api/usage/summary")).json()
    assert summary["served"] == 1 and str(personal.id) not in str(summary)
    assert (await http.get(f"/api/memory/{personal.id}/usage")).status_code == 404
    act_as("alice")
    assert (await http.get("/api/usage/summary")).json()["served"] == 2
    act_as("carol")
    assert (await http.get("/api/usage/summary")).json()["served"] == 0  # nothing carol owns


async def test_who_read_my_memories(env):
    http, act_as = env["http"], env["act_as"]
    note = await env["seed"]("Atlas deploys on Fridays")
    personal = await env["seed"]("Alice prefers metric units", scope="user", owner="alice", actor="alice")
    await _audit(env, "memory.read", "carol", note.id, minutes_ago=10)
    await _audit(env, "memory.read", "carol", note.id, minutes_ago=5, origin="dashboard")
    await _audit(env, "memory.read", "alice-agent", personal.id)
    await _audit(env, "memory.read", "carol", personal.id, decision="denied")
    body = (await http.get("/api/me/reads")).json()
    assert [(r["actor_id"], r["count"], r["denied"], r["via_dashboard"]) for r in body["readers"]] == [
        ("carol", 2, 1, True)]
    assert body["summary"]["reads_by_others"] == 2 and body["summary"]["personal_by_others"] == 0
    assert [m["id"] for m in body["top_memories"]] == [str(note.id)]
    everyone = (await http.get("/api/me/reads", params={"who": "all"})).json()
    assert {r["actor_id"] for r in everyone["readers"]} == {"carol", "alice-agent"}
    act_as("carol")
    assert (await http.get("/api/me/reads")).json()["readers"] == []
    act_as("admin", "admin")
    assert (await http.get("/api/me/reads")).status_code == 403


async def test_my_activity_includes_others_only_on_my_requests(env):
    http, act_as = env["http"], env["act_as"]
    await _audit(env, "memory.write", "alice")
    await _audit(env, "memory.search", "alice-agent")
    await _audit(env, "request.read", "bob", owner="alice", request_id="r-1")
    await _audit(env, "request.read", "bob", owner="carol", request_id="r-2")
    await _audit(env, "memory.read", "bob", owner="alice")  # bob's own activity, not about a request
    await _audit(env, "memory.write", "alice", decision="denied")
    body = (await http.get("/api/audit")).json()
    assert sorted((e["actor_id"], e["event_type"]) for e in body["items"]) == [
        ("alice", "memory.write"), ("alice", "memory.write"), ("alice-agent", "memory.search"), ("bob", "request.read")]
    assert body["denied_total"] == 1 and body["operations"]["request.read"] == "Request opened by a reviewer"
    assert {row["actor_id"]: row["count"] for row in body["by_actor"]} == {
        "alice": 2, "alice-agent": 1, "bob": 1,
    }
    assert body["other_actor_events"] == 0
    denied = (await http.get("/api/audit", params={"decision": "denied"})).json()
    assert denied["total"] == 1
    only = (await http.get("/api/audit", params={"event_type": ["memory.search"]})).json()
    assert [e["actor_id"] for e in only["items"]] == ["alice-agent"]
    assert only["by_actor"] == [{"actor_id": "alice-agent", "count": 1,
                                 "last": only["items"][0]["timestamp"]}]
    act_as("carol")
    assert [e["owner_id"] for e in (await http.get("/api/audit")).json()["items"]] == ["carol"]
    act_as("admin", "admin")
    assert (await http.get("/api/audit")).status_code == 403



async def test_admin_actions_on_my_agents_show_in_my_activity(env):
    """An Admin binding, suspending or revoking a key of my agent is about me; their other work is not."""
    http = env["http"]
    await _audit(env, "identity.owner_changed", "admin", owner="alice", client_id="alice-agent")
    await _audit(env, "identity.key_revoked", "admin", owner="alice", client_id="alice-agent")
    await _audit(env, "identity.key_issued", "admin", owner="alice", client_id="alice-agent")  # not owner-visible
    await _audit(env, "project.created", "admin", owner="admin")
    body = (await http.get("/api/audit")).json()
    assert sorted(e["event_type"] for e in body["items"]) == ["identity.key_revoked", "identity.owner_changed"]
    assert body["operations"] == {
        "identity.key_revoked": "API key revoked", "identity.owner_changed": "Agent owner changed"}


async def test_the_event_catalogue_is_served_to_every_viewer(env):
    http, act_as = env["http"], env["act_as"]
    for who in (("alice",), ("admin", "admin")):
        act_as(*who)
        rows = {r["name"]: r for r in (await http.get("/api/audit/event-types")).json()["items"]}
        assert rows["memory.served"] == {"name": "memory.served", "domain": "memory", "domain_label": "Memories",
                                         "label": "Served by search", "owner": "memory_owner"}
        assert rows["request.decided"]["owner"] == "requester"

async def test_opening_a_memory_in_the_dashboard_is_a_read(env):
    http, act_as = env["http"], env["act_as"]
    note = await env["seed"]("Atlas deploys on Fridays")
    personal = await env["seed"]("Alice prefers metric units", scope="user", owner="alice", actor="alice")
    act_as("carol")
    assert (await http.get(f"/api/memory/{note.id}/context")).status_code == 200
    reads = await _rows(env, event_type="memory.read", memory_id=note.id)
    assert [(r.actor_id, r.event_metadata) for r in reads] == [("carol", {"origin": "dashboard"})]
    act_as("admin", "admin")
    assert (await http.get(f"/api/memory/{personal.id}/context")).status_code == 404
    assert await _rows(env, event_type="memory.read", memory_id=personal.id) == []


async def test_denied_events_survive_a_rollback_and_allowed_ones_do_not(env):
    async with env["sessions"]() as db:
        for decision in ("denied", "allowed"):
            await record_event(db, "memory.read", "bot-1", "bot-1", "project", "alice", None, decision, TENANT,
                               {"probe": decision})
        await db.rollback()
    assert [r.decision for r in await _rows(env, actor_id="bot-1")] == ["denied"]


async def test_served_rows_take_scope_and_owner_from_the_memory(env):
    note = await env["seed"]("Atlas deploys on Fridays")
    personal = await env["seed"]("Alice prefers metric units", scope="user", owner="alice", actor="alice")
    async with env["sessions"]() as db:
        await record_served(db, actor_id="bot-1", driver_id="bot-1", tenant_id=TENANT, query_id="q-1",
                            served=[(str(note.id), "full"), (personal.id, "stub"), (uuid.uuid4(), "stub")])
        await db.commit()
    rows = await _rows(env, event_type="memory.served")
    assert [(r.memory_id, r.scope, r.owner_id, r.event_metadata["delivery"], r.event_metadata["rank"])
            for r in rows] == [(note.id, "project", "alice", "full", 1), (personal.id, "user", "alice", "stub", 2)]


async def test_optional_audit_failure_leaves_search_transaction_usable(env):
    note = await env["seed"]("Audit savepoint probe")
    async with env["sessions"]() as db:
        # NOT VALID avoids rejecting historical rows while forcing a real
        # PostgreSQL statement error on each new optional audit insert.
        await db.execute(text(
            "ALTER TABLE audit_log ADD CONSTRAINT test_optional_audit_failure "
            "CHECK (event_type NOT IN ('memory.served', 'memory.read')) NOT VALID"
        ))
        await record_event(db, "memory.read", "bot-1", "bot-1", "project", "alice", note.id,
                           "allowed", TENANT)
        await record_served(db, actor_id="bot-1", driver_id="bot-1", tenant_id=TENANT,
                            served=[(note.id, "full")])
        assert (await db.execute(text("SELECT 1"))).scalar_one() == 1
        await db.rollback()  # Also removes the temporary constraint.
