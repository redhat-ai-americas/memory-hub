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
    assert data["agent_usage"] is not None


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
    assert data["agent_usage"] is None
