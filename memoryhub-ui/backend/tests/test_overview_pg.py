# ruff: noqa: F811 - imported pytest fixtures share names with test parameters
"""Overview uses browse visibility and the same person/service audit filters."""

from datetime import UTC, datetime

from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.memory import MemoryNode

from tests.test_admin_audit_pg import audit_env  # noqa: F401 - shared PostgreSQL fixture
from tests.test_admin_privacy_pg import database, env  # noqa: F401 - shared PostgreSQL fixtures


async def test_person_overview_excludes_other_people_and_tenants(env):
    env["act_as"]("alice")
    visible = await env["seed"]("Visible project note", scope="project", owner="alice")
    await env["seed"]("My private note", scope="user", owner="alice")
    hidden = await env["seed"]("Someone else's private note", scope="user", owner="dana")
    await env["audit"]("memory.search", "alice-agent")
    async with env["sessions"]() as db:
        (await db.get(MemoryNode, visible.id)).domains = ["visible-domain"]
        (await db.get(MemoryNode, hidden.id)).domains = ["private-domain"]
        db.add(AuditLog(event_type="memory.search", actor_id="bob-agent", driver_id="bob-agent",
                        scope="project", owner_id="bob", decision="allowed",
                        tenant_id="tenant-privacy", timestamp=datetime.now(UTC)))
        await db.commit()

    response = await env["http"].get("/api/overview?days=7")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["memories"]["current"] == 2
    assert data["searches"]["last_24h"] == 1
    assert data["visibility"] == "own"
    assert data["categories"] == [{"name": "visible-domain", "memory_count": 1}]
    assert data["category_assignments_total"] == 1
    assert data["category_names_total"] == 1
    assert data["agent_usage"] is not None


async def test_category_aggregates_count_distinct_visible_assignments_and_full_totals(env):
    domain_tags = [f"domain-{index:02}" for index in range(10)]
    created = await env["http"].post("/api/memories", json={
        "content": "A categorized project memory",
        "scope": "project",
        "scope_id": "atlas-p",
        "domains": [*domain_tags, "domain-00", "   "],
    })
    assert created.status_code == 201, created.text
    second = await env["seed"]("Another categorized project memory")
    hidden = await env["seed"]("Another person's private memory", scope="user", owner="dana", actor="dana-agent")
    async with env["sessions"]() as db:
        (await db.get(MemoryNode, second.id)).domains = ["domain-00", "domain-09"]
        (await db.get(MemoryNode, hidden.id)).domains = ["private-only"]
        await db.commit()

    response = await env["http"].get("/api/overview")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["category_assignments_total"] == 12
    assert data["category_names_total"] == 10
    assert data["categories"] == [
        {"name": "domain-00", "memory_count": 2},
        {"name": "domain-09", "memory_count": 2},
        *[{"name": f"domain-{index:02}", "memory_count": 1} for index in range(1, 7)],
    ]
    assert all(item["name"] != "private-only" for item in data["categories"])

    env["act_as"]("admin", "admin")
    admin_data = (await env["http"].get("/api/overview")).json()
    assert admin_data["category_assignments_total"] == 12
    assert admin_data["category_names_total"] == 10
    assert all(item["name"] != "private-only" for item in admin_data["categories"])


async def test_person_recent_activity_links_only_readable_memories(audit_env):
    visible = await audit_env["seed"]("Shared project note")
    hidden = await audit_env["seed"]("Another person's private note", scope="user", owner="dana",
                                     actor="dana-agent")
    await audit_env["audit"]("memory.read", "alice-agent", visible.id, minutes_ago=1)
    await audit_env["audit"]("memory.read", "alice-agent", hidden.id)
    audit_env["act_as"]("alice")

    response = await audit_env["http"].get("/api/overview")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["my_agents"] >= 1
    recent = [row for row in data["recent"] if row["event_type"] == "memory.read"]
    assert len(recent) == 2
    assert recent[0]["memory_id"] is None
    assert recent[1]["memory_id"] == str(visible.id)


async def test_admin_overview_counts_service_activity_but_no_human_activity(audit_env):
    audit_env["act_as"]("admin", "admin")
    async with audit_env["sessions"]() as db:
        for actor in ("ingest-bot", "alice", "alice-agent"):
            db.add(AuditLog(event_type="memory.search", actor_id=actor, driver_id=actor,
                            scope="project", owner_id=actor, decision="allowed",
                            tenant_id="tenant-privacy", timestamp=datetime.now(UTC)))
        await db.commit()
    response = await audit_env["http"].get("/api/overview?days=7")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["searches"]["last_24h"] == 1
    assert data["visibility"] == "service_and_self"
    assert data["agent_usage"]["served"] == 0
    assert any(row["actor"] == "ingest-bot" and row["searches"] >= 1 for row in data["actor_activity"])
    assert all(event["actor_id"] not in {"alice", "alice-agent"} for event in data["recent"])


async def test_admin_overview_ranges_and_recent_activity_preserve_audit_visibility(audit_env):
    audit_env["act_as"]("admin", "admin")
    async with audit_env["sessions"]() as db:
        for actor in ("ingest-bot", "alice", "alice-agent"):
            db.add(AuditLog(event_type="memory.search", actor_id=actor, driver_id=actor,
                            scope="project", owner_id=actor, decision="allowed",
                            tenant_id="tenant-privacy", timestamp=datetime.now(UTC)))
        await db.commit()
    for period, bucket_seconds in (("1h", 60), ("12h", 3600), ("1d", 3600), ("7d", 86400),
                                   ("30d", 86400), ("all", 7 * 86400)):
        response = await audit_env["http"].get(f"/api/overview?period={period}")
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["activity_period"] == period
        assert data["activity_bucket_seconds"] == bucket_seconds
        assert data["searches"]["last_24h"] == 1
        assert all(row["actor"] != "alice" and row["actor"] != "alice-agent"
                   for row in data["actor_activity"])
        assert all(row["actor_id"] != "alice" and row["actor_id"] != "alice-agent"
                   for row in data["recent"])
    assert (await audit_env["http"].get("/api/overview?period=invalid")).status_code == 422


async def test_admin_usage_counts_only_unbound_service_deliveries(audit_env):
    shared = await audit_env["seed"]("Shared guidance", owner="ingest-bot", actor="ingest-bot")
    await audit_env["audit"]("memory.served", "ingest-bot", shared.id, delivery="stub")
    await audit_env["audit"]("memory.served", "alice-agent", shared.id, delivery="stub")
    audit_env["act_as"]("admin", "admin")
    response = await audit_env["http"].get("/api/overview")
    assert response.status_code == 200, response.text
    usage = response.json()["agent_usage"]
    assert usage["served"] == 1
    assert usage["skipped"] == 1
    assert usage["used"] == 0
