# ruff: noqa: F811 - the shared fixtures are imported from test_admin_privacy_pg
"""Preferences, tenant settings and notifications against a real PostgreSQL database.

Covers the effective preferences (built-in, tenant defaults, saved), the
versioned memory-behavior profile, who may read and change what, tenant
isolation, the personal export, the notification feed read from audit
events, row locks on concurrent saves, and audit failures that roll the
change back. MCP and Dreaming read the same preferences through
``prefs_for_identity``; that is covered here against the database too.

Uses the fixtures of test_admin_privacy_pg.py (project atlas-p: alice and
carol members, bob project admin; alice owns alice-agent). Skips without the
integration database, like that module.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from memoryhub_core.authorization.human import Access, Principal
from memoryhub_core.models.agent_owner import AgentOwner
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.conversation import ConversationThread
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.user_prefs import TenantSettings, UserPreference
from memoryhub_core.services import user_prefs
from memoryhub_core.services.dreaming import extract_from_thread
from sqlalchemy import delete, select, update

from tests.test_admin_privacy_pg import TENANT, database, env  # noqa: F401 - shared fixtures

OTHER = "tenant-elsewhere"


@pytest.fixture
async def prefs_env(env):
    async def clean():
        async with env["sessions"]() as db:
            for model in (UserPreference, TenantSettings, AgentOwner):
                await db.execute(delete(model).where(model.tenant_id.in_([TENANT, OTHER])))
            await db.execute(delete(AuditLog).where(AuditLog.tenant_id == OTHER))
            await db.execute(delete(ConversationThread).where(ConversationThread.tenant_id == TENANT))
            await db.commit()

    await clean()
    async with env["sessions"]() as db:
        db.add(AgentOwner(tenant_id=TENANT, client_id="alice-agent", owner="alice"))
        await db.commit()
    yield env
    await clean()


async def _event(env, event_type, actor, *, owner="alice", memory_id=None, tenant=TENANT, decision="allowed",
                 minutes_ago=0.0, **metadata):
    async with env["sessions"]() as db:
        db.add(AuditLog(event_type=event_type, actor_id=actor, driver_id=actor, scope="user", owner_id=owner,
                        memory_id=memory_id, decision=decision, tenant_id=tenant, event_metadata=metadata or None,
                        timestamp=datetime.now(UTC) - timedelta(minutes=minutes_ago)))
        await db.commit()


async def _events(env, event_type):
    async with env["sessions"]() as db:
        return (await db.execute(select(AuditLog).where(AuditLog.tenant_id == TENANT,
                                                        AuditLog.event_type == event_type)
                                 .order_by(AuditLog.id))).scalars().all()


async def test_tenant_quota_usage_matches_the_write_guard(prefs_env):
    http, act_as = prefs_env["http"], prefs_env["act_as"]
    first = await prefs_env["seed"]("First quota root")
    await prefs_env["new_version"](first.id, "Updated quota root")
    await prefs_env["seed"]("Second quota root", scope="user")
    assert (await http.get("/api/admin/quota-usage")).status_code == 403

    act_as("admin", "admin")
    saved = await http.patch("/api/admin/settings", json={"quotas": {"tenant_memory_quota": 2}})
    assert saved.status_code == 200, saved.text
    usage = await http.get("/api/admin/quota-usage")
    assert usage.status_code == 200, usage.text
    assert usage.json() == {"used": 2, "limit": 2, "remaining": 0}
    async with prefs_env["sessions"]() as db:
        with pytest.raises(user_prefs.TenantQuotaExceededError):
            await user_prefs.enforce_memory_quota(db, tenant_id=TENANT, scope="organizational", scope_id=None)


# ------------------------------------------------------------------ preferences


async def test_preferences_start_from_defaults_and_the_profile_is_versioned(prefs_env):
    http = prefs_env["http"]
    body = (await http.get("/api/me/prefs")).json()
    assert body["saved"] is False
    assert body["prefs"]["write"] == {"default_scope": "user", "default_weight": 0.7}
    assert body["prefs"]["behavior"]["template"] == "balanced" and body["prefs"]["behavior"]["revision"] == 0
    assert body["profile"]["enforced"] == ["personal_data", "custom_exclude"]
    assert body["account"]["agents"] == ["alice-agent"] and body["account"]["projects"] == ["atlas-p"]

    saved = await http.patch("/api/me/prefs", json={"write": {"default_weight": 0.45},
                                                     "behavior": {"custom_exclude": ["salary", " Salary "]}})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["saved"] is True and body["prefs"]["write"]["default_weight"] == 0.45
    assert body["prefs"]["behavior"]["custom_exclude"] == ["salary"]
    assert body["prefs"]["behavior"]["revision"] == 1 and body["prefs"]["behavior"]["template"] == "balanced"

    body = (await http.patch("/api/me/prefs", json={"behavior": {"cadence": "explicit"}})).json()
    behavior = body["prefs"]["behavior"]
    assert (behavior["revision"], behavior["template"], behavior["cadence"]) == (2, "custom", "explicit")
    assert [h["revision"] for h in body["behavior_history"]] == [1]
    assert body["behavior_history"][0]["cadence"] == "session_end"

    # Saving the same values again writes nothing.
    await http.patch("/api/me/prefs", json={"behavior": {"cadence": "explicit"}})
    events = await _events(prefs_env, "settings.preferences_changed")
    assert [e.event_metadata["changed"] for e in events] == [
        ["write.default_weight", "behavior"], ["behavior"]]
    assert all(e.actor_id == e.owner_id == "alice" for e in events)


@pytest.mark.parametrize("patch", [
    {"write": {"default_weight": 1.5}},
    {"write": {"default_scope": "enterprise"}},
    {"behavior": {"custom_exclude": ["x" * 201]}},
    {"behavior": {"custom_exclude": [f"topic {i}" for i in range(21)]}},
    {"behavior": {"include": ["passwords"]}},
    {"privacy": {"allow_promotion_by_others": True}},
    {"write": {"default_wieght": 0.5}},
])
async def test_an_invalid_change_is_refused_and_saves_nothing(prefs_env, patch):
    http = prefs_env["http"]
    response = await http.patch("/api/me/prefs", json=patch)
    assert response.status_code == 422, response.text
    async with prefs_env["sessions"]() as db:
        assert (await db.get(UserPreference, (TENANT, "alice"))) is None
    assert await _events(prefs_env, "settings.preferences_changed") == []


async def test_people_and_admins_each_reach_only_their_own_settings(prefs_env):
    http, act_as = prefs_env["http"], prefs_env["act_as"]
    act_as("admin", "admin")
    for method, path in (("GET", "/api/me/prefs"), ("PATCH", "/api/me/prefs"), ("GET", "/api/me/export")):
        response = await http.request(method, path, json={} if method == "PATCH" else None)
        assert response.status_code == 403, (method, path)
    # Admins still have a notification feed.
    assert (await http.get("/api/notifications")).status_code == 200
    act_as("alice")
    assert (await http.get("/api/admin/settings")).status_code == 403
    response = await http.patch("/api/admin/settings", json={"governance": {"notify_review_reads": False}})
    assert response.status_code == 403
    async with prefs_env["sessions"]() as db:
        assert (await db.get(TenantSettings, TENANT)) is None


# ------------------------------------------------------------- tenant defaults


async def test_tenant_defaults_reach_people_who_saved_nothing(prefs_env):
    http, act_as = prefs_env["http"], prefs_env["act_as"]
    await http.patch("/api/me/prefs", json={"write": {"default_weight": 0.9}})  # alice saves hers
    act_as("admin", "admin")
    before = (await http.get("/api/admin/settings")).json()
    assert before["meta"] == {"updated_at": None, "updated_by": None, "persisted": False}
    assert before["platform"]["tenant_id"] == TENANT
    alias = await http.get("/api/settings")
    assert alias.status_code == 200 and alias.json()["values"]["retrieval"]["max_results"] == 10
    assert alias.json()["mcp"]["public_url"]
    response = await http.patch("/api/admin/settings", json={
        "organization": {"name": "Lumen Robotics", "time_zone": "Europe/Dublin"},
        "user_defaults": {"write": {"default_weight": 0.3}, "behavior_template": "conservative",
                          "dreaming_enabled": False},
        "retrieval": {"max_results": 25, "max_response_tokens": 8000},
        "quotas": {"default_project_quota": 100, "key_lifetime_days": 60},
        "audit": {"retention": {"conversation_days": 14}},
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["values"]["organization"] == {"name": "Lumen Robotics", "contact_email": None,
                                              "time_zone": "Europe/Dublin"}
    assert body["meta"]["updated_by"] == "admin" and body["meta"]["persisted"] is True
    assert body["values"]["retrieval"]["max_results"] == 25
    assert body["values"]["quotas"]["key_lifetime_days"] == 60
    assert body["values"]["audit"]["retention"]["conversation_days"] == 14
    [event] = await _events(prefs_env, "settings.tenant_changed")
    assert event.actor_id == "admin" and set(event.event_metadata["changed"]) == {
        "organization.name", "organization.time_zone", "user_defaults.write.default_weight",
        "user_defaults.behavior_template", "user_defaults.dreaming_enabled",
        "retrieval.max_results", "retrieval.max_response_tokens",
        "quotas.default_project_quota", "quotas.key_lifetime_days",
        "audit.retention.conversation_days"}
    assert event.event_metadata["before"]["organization.name"] == ""
    assert event.event_metadata["after"]["organization.name"] == "Lumen Robotics"
    assert event.event_metadata["before"]["user_defaults.write.default_weight"] == 0.7
    assert event.event_metadata["after"]["user_defaults.write.default_weight"] == 0.3

    act_as("carol")
    carol = (await http.get("/api/me/prefs")).json()["prefs"]
    assert carol["write"]["default_weight"] == 0.3 and carol["behavior"]["template"] == "conservative"
    assert carol["dreaming"]["enabled"] is False
    act_as("alice")
    alice = (await http.get("/api/me/prefs")).json()["prefs"]
    assert alice["write"]["default_weight"] == 0.9 and alice["behavior"]["template"] == "balanced"

    act_as("admin", "admin")
    for bad in ({"organization": {"time_zone": "Mars/Base"}}, {"organization": {"contact_email": "nope"}},
                {"retrieval": {"max_results": 0}}, {"user_defaults": {"behavior_template": "custom"}}):
        assert (await http.patch("/api/admin/settings", json=bad)).status_code == 422, bad


async def test_tenants_never_share_preferences_settings_bindings_or_notifications(prefs_env):
    sessions = prefs_env["sessions"]
    async with sessions() as db:
        db.add(TenantSettings(tenant_id=OTHER, values={"user_defaults": {"write": {"default_weight": 0.1}}}))
        db.add(UserPreference(tenant_id=OTHER, user_id="carol", prefs={"dreaming": {"enabled": False}}))
        db.add(AgentOwner(tenant_id=OTHER, client_id="carol-agent", owner="carol"))
        await db.commit()
    await _event(prefs_env, "request.decided", "dosei", owner="alice", tenant=OTHER, kind="promotion",
                 outcome="approved", request_id=str(uuid.uuid4()))

    async with sessions() as db:
        person, prefs = await user_prefs.prefs_for_identity(db, TENANT, "carol-agent")
        assert person == "carol-agent" and prefs["write"]["default_weight"] == 0.7
        person, prefs = await user_prefs.prefs_for_identity(db, TENANT, "carol")
        assert prefs["dreaming"]["enabled"] is True
    http, act_as = prefs_env["http"], prefs_env["act_as"]
    act_as("carol")
    assert (await http.get("/api/me/prefs")).json()["prefs"]["write"]["default_weight"] == 0.7
    act_as("alice")
    assert (await http.get("/api/notifications")).json() == {"items": [], "unread": 0, "seen_at": None}


# -------------------------------------------------------------- agents and MCP


async def test_an_agent_gets_its_persons_preferences_and_dreaming_skips_opted_out_people(prefs_env, monkeypatch):
    http, sessions = prefs_env["http"], prefs_env["sessions"]
    await http.patch("/api/me/prefs", json={"write": {"default_weight": 0.35}, "dreaming": {"enabled": False},
                                            "behavior": {"custom_exclude": ["salary"]}})
    async with sessions() as db:
        person, prefs = await user_prefs.prefs_for_identity(db, TENANT, "alice-agent")
    assert person == "alice" and prefs["write"]["default_weight"] == 0.35
    assert user_prefs.never_store_hit("Her salary is under review", prefs) == "salary"
    assert user_prefs.never_store_hit("Salary-band tables live in the wiki", prefs) == "salary"
    assert user_prefs.never_store_hit("The salaryman novel", prefs) is None

    monkeypatch.setenv("MEMORYHUB_CONV_EXTRACTION_MODEL", "test-model")
    monkeypatch.setenv("MEMORYHUB_CONV_EXTRACTION_MODEL_URL", "http://127.0.0.1:9/v1")
    async with sessions() as db:
        thread = ConversationThread(scope="user", owner_id="alice-agent", tenant_id=TENANT, participant_ids=[])
        db.add(thread)
        await db.commit()
        result = await extract_from_thread(db, thread_id=thread.id, tenant_id=TENANT, owner_id="alice-agent",
                                           embedding_service=None)
    assert result["skipped"] == "dreaming_disabled" and result["extracted_count"] == 0


# ------------------------------------------------------------------- export


async def test_export_holds_only_the_persons_own_personal_memories(prefs_env):
    http, seed, sessions = prefs_env["http"], prefs_env["seed"], prefs_env["sessions"]
    mine = await seed("I prefer metric units", scope="user", owner="alice", actor="alice")
    by_agent = await seed("Alice's agent notes her calendar is in UTC", scope="user", owner="alice-agent")
    old = await seed("Draft standup notes", scope="user", owner="alice", actor="alice")
    newer = await prefs_env["new_version"](old.id, "Standup notes, final")
    gone = await seed("Discarded idea", scope="user", owner="alice", actor="alice")
    spilled = await seed("Long personal memory with an object-store body", scope="user", owner="alice", actor="alice")
    await seed("Atlas deploys on Fridays", scope="project", owner="alice")  # shared, though alice owns it
    await seed("Dana's private note", scope="user", owner="dana", actor="dana")
    async with sessions() as db:
        await db.execute(update(MemoryNode).where(MemoryNode.id == gone.id).values(deleted_at=datetime.now(UTC)))
        await db.execute(
            update(MemoryNode).where(MemoryNode.id == spilled.id).values(
                storage_type="s3", content_ref="test/personal-content", content="Long personal memory"
            )
        )
        await db.commit()

    response = await http.get("/api/me/export")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    rows = [json.loads(line) for line in response.text.splitlines()]
    assert {r["id"] for r in rows} == {str(mine.id), str(by_agent.id), str(newer.id), str(spilled.id)}
    assert {r["scope"] for r in rows} == {"user"}
    assert {r["id"]: r["content_truncated"] for r in rows} == {
        str(mine.id): False, str(by_agent.id): False, str(newer.id): False, str(spilled.id): True}
    assert (await http.get("/api/me/prefs")).json()["account"]["own_memories"] == 4


# ------------------------------------------------------------- notifications


async def test_the_feed_shows_what_others_did_that_concerns_the_person(prefs_env):
    http, act_as, seed = prefs_env["http"], prefs_env["act_as"], prefs_env["seed"]
    memory = await seed("Gripper limit is 11 Nm", scope="user", owner="alice-agent")
    request_id = str(uuid.uuid4())
    await _event(prefs_env, "request.decided", "dosei", kind="promotion", outcome="approved",
                 request_id=request_id, minutes_ago=5)
    await _event(prefs_env, "request.read", "bob", kind="project_access", request_id=request_id, minutes_ago=6)
    await _event(prefs_env, "memory.contradiction_reported", "carol", owner="alice-agent", memory_id=memory.id,
                 minutes_ago=4)
    await _event(prefs_env, "admin.quarantine", "svc-incident", owner="alice-agent", memory_id=memory.id,
                 minutes_ago=3, incident_reference="INC-42")
    await _event(prefs_env, "identity.key_revoked", "admin", minutes_ago=2)
    # Not notifications: alice's own and her agent's actions, other people's requests, reads of a
    # memory, denied events and events of another tenant.
    await _event(prefs_env, "memory.contradiction_reported", "alice-agent", owner="alice-agent",
                 memory_id=memory.id)
    await _event(prefs_env, "request.decided", "alice", kind="promotion", outcome="approved")
    await _event(prefs_env, "request.decided", "dosei", owner="carol", kind="restore", outcome="rejected")
    await _event(prefs_env, "memory.read", "carol", owner="alice-agent", memory_id=memory.id)
    await _event(prefs_env, "admin.quarantine", "svc-incident", owner="alice-agent", decision="denied")
    await _event(prefs_env, "request.decided", "dosei", tenant=OTHER, kind="restore", outcome="approved")

    feed = (await http.get("/api/notifications")).json()
    assert [(i["event_type"], i["kind"], i["severity"]) for i in feed["items"]] == [
        ("identity.key_revoked", "identity", "warning"),
        ("admin.quarantine", "break_glass", "danger"),
        ("memory.contradiction_reported", "contradiction", "warning"),
        ("request.decided", "review", "info"),
        ("request.read", "reads", "info"),
    ]
    assert feed["unread"] == 5 and all(i["unread"] for i in feed["items"])
    decided = feed["items"][3]
    assert decided["title"] == "Your promotion request was approved"
    assert decided["href"] == f"/review?tab=decided&id={request_id}"
    incident = feed["items"][1]
    assert incident["body"] == "Incident reference: INC-42." and incident["href"] == f"/memory/{memory.id}"
    # No memory content and no reporter's name in the feed.
    text = json.dumps(feed)
    assert "Gripper" not in text and "carol" not in text and "bob" not in text

    # The tenant can stop review reads from notifying.
    act_as("admin", "admin")
    await http.patch("/api/admin/settings", json={"governance": {"notify_review_reads": False}})
    act_as("alice")
    feed = (await http.get("/api/notifications")).json()
    assert "request.read" not in {i["event_type"] for i in feed["items"]} and feed["unread"] == 4

    # carol sees her own decision only.
    act_as("carol")
    assert [i["event_type"] for i in (await http.get("/api/notifications")).json()["items"]] == ["request.decided"]


async def test_marking_read_moves_forward_only_and_new_events_are_unread(prefs_env):
    http = prefs_env["http"]
    await _event(prefs_env, "request.decided", "dosei", kind="restore", outcome="rejected", minutes_ago=10)
    read = await http.post("/api/notifications/read", json={})
    assert read.status_code == 200 and read.json()["unread"] == 0
    seen = read.json()["seen_at"]
    earlier = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    assert (await http.post("/api/notifications/read", json={"until": earlier})).json()["seen_at"] == seen
    assert (await http.post("/api/notifications/read", json={"until": "yesterday"})).status_code == 422
    assert (await http.post("/api/notifications/read", json={"until": "2026-11-30T10:00:00"})).status_code == 422

    await _event(prefs_env, "request.decided", "dosei", kind="promotion", outcome="approved")
    feed = (await http.get("/api/notifications")).json()
    assert feed["unread"] == 1 and [i["unread"] for i in feed["items"]] == [True, False]
    # Reading the feed records nothing; it is not an audited action.
    assert await _events(prefs_env, "settings.preferences_changed") == []
    # Marking read keeps the person's other preferences unsaved (defaults still apply).
    assert (await http.get("/api/me/prefs")).json()["saved"] is False


# ------------------------------------------------------- locks and atomicity


async def test_concurrent_saves_keep_both_changes_and_distinct_revisions(prefs_env):
    sessions = prefs_env["sessions"]
    alice = Access(principal=Principal("alice", "user", TENANT), agents={"alice-agent"})

    async def save(patch):
        async with sessions() as db:
            await user_prefs.update_my_prefs(db, alice, patch)
            await asyncio.sleep(0.05)  # hold the row lock while the other save waits
            await db.commit()

    await asyncio.gather(save({"behavior": {"cadence": "explicit"}}),
                         save({"behavior": {"update": "ask"}, "write": {"default_weight": 0.2}}))
    async with sessions() as db:
        view = await user_prefs.load_prefs(db, TENANT, "alice")
    assert (view.behavior["cadence"], view.behavior["update"], view.prefs["write"]["default_weight"]) == (
        "explicit", "ask", 0.2)
    assert view.behavior["revision"] == 2 and [h["revision"] for h in view.behavior_history] == [1]


async def test_concurrent_tenant_saves_keep_both_changes_after_prior_reads(prefs_env):
    sessions = prefs_env["sessions"]
    admin = Access(principal=Principal("admin", "admin", TENANT))
    async with sessions() as db:
        await user_prefs.update_tenant_settings(db, admin, {"organization": {"name": "Lumen"}})
        await db.commit()

    ready = asyncio.Event()
    waiting = 0

    async def save(patch):
        nonlocal waiting
        async with sessions() as db:
            await user_prefs.tenant_values(db, TENANT)
            waiting += 1
            if waiting == 2:
                ready.set()
            await ready.wait()
            await user_prefs.update_tenant_settings(db, admin, patch)
            await db.commit()

    await asyncio.gather(
        save({"organization": {"time_zone": "Europe/Dublin"}}),
        save({"governance": {"notify_review_reads": False}}),
    )
    async with sessions() as db:
        values, _ = await user_prefs.tenant_values(db, TENANT)
    assert values["organization"]["time_zone"] == "Europe/Dublin"
    assert values["governance"]["notify_review_reads"] is False


@pytest.mark.parametrize("path, patch, role", [
    ("/api/me/prefs", {"write": {"default_weight": 0.2}}, "user"),
    ("/api/admin/settings", {"organization": {"name": "Lumen"}}, "admin"),
])
async def test_an_audit_failure_rolls_the_change_back(prefs_env, monkeypatch, path, patch, role):
    def broken_audit(db, *, metadata=None, **kwargs):
        # The same row stage_event would add, with a decision the table refuses.
        db.add(AuditLog(**kwargs, driver_id=kwargs["actor_id"], decision="broken", event_metadata=metadata))

    monkeypatch.setattr(user_prefs, "stage_event", broken_audit)
    http, act_as = prefs_env["http"], prefs_env["act_as"]
    act_as("alice" if role == "user" else "admin", role)
    with pytest.raises(Exception, match="ck_audit_decision"):
        await http.patch(path, json=patch)
    async with prefs_env["sessions"]() as db:
        row = await (db.get(UserPreference, (TENANT, "alice")) if role == "user" else db.get(TenantSettings, TENANT))
        assert row is None or not (row.prefs if role == "user" else row.values)
