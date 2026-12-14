# ruff: noqa: F811 - shared fixtures are imported from test_admin_privacy_pg
"""Rule hit counters use the write pipeline and preserve tenant privacy."""

import pytest
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.schemas import MemoryNodeCreate
from memoryhub_core.services.curation.rules import insert_rule
from memoryhub_core.services.embeddings import MockEmbeddingService
from memoryhub_core.services.memory import create_memory
from sqlalchemy import func, select

from tests.test_admin_privacy_pg import TENANT, database, env  # noqa: F401


@pytest.fixture(autouse=True)
def reset_rule_seed_cache(env):
    # The shared PG fixture removes rules for this tenant before each test.
    from memoryhub_core.services.curation.pipeline import _seeded_tenants

    _seeded_tenants.discard(TENANT)


async def test_allowed_and_denied_matches_share_the_write_pipeline(env):
    async with env["sessions"]() as db:
        await insert_rule(db, {
            "name": "torque", "trigger": "on_write", "tier": "regex",
            "config": {"pattern": "torque"}, "action": "flag", "layer": "user",
            "owner_id": "alice", "priority": 5, "enabled": True,
        }, tenant_id=TENANT)
        created, result = await create_memory(MemoryNodeCreate(
            content="The torque setting is 17 Nm", scope="project", scope_id="atlas-p",
            owner_id="alice", actor_id="alice-agent", weight=0.7,
        ), db, MockEmbeddingService(), tenant_id=TENANT)
        assert created is not None and result["matched_rules"] == ["torque"]

    async with env["sessions"]() as db:
        blocked, result = await create_memory(MemoryNodeCreate(
            content="Contact alice@example.com", scope="user",
            owner_id="alice", actor_id="alice-agent", weight=0.7,
        ), db, MockEmbeddingService(), tenant_id=TENANT)
        assert blocked is None and result["matched_rules"] == ["pii_scan"]
        await db.rollback()

    response = await env["http"].get("/api/rules/matches")
    assert response.status_code == 200, response.text
    assert response.json()["counts"]["torque"] == 1
    assert response.json()["counts"]["pii_scan"] == 1

    async with env["sessions"]() as db:
        events = (await db.execute(select(AuditLog).where(
            AuditLog.tenant_id == TENANT,
            AuditLog.event_type == "curation.rule_matched",
        ))).scalars().all()
    assert {(event.event_metadata["rule"], event.decision) for event in events} == {
        ("torque", "allowed"), ("pii_scan", "denied"),
    }
    assert all(event.event_metadata.keys() == {"rule"} for event in events)


async def test_counts_exclude_other_people_and_tenants(env):
    async with env["sessions"]() as db:
        for tenant, owner, actor in (
            (TENANT, "carol", "carol"),
            ("another-tenant", "alice", "alice-agent"),
            (TENANT, "carol", "alice-agent"),
        ):
            db.add(AuditLog(
                event_type="curation.rule_matched", actor_id=actor,
                driver_id=actor, scope="project", owner_id=owner,
                decision="allowed", tenant_id=tenant,
                event_metadata={"rule": "pii_scan"},
            ))
        await db.commit()
    assert (await env["http"].get("/api/rules/matches")).json()["counts"].get("pii_scan", 0) == 0
    env["act_as"]("admin", "admin")
    result = (await env["http"].get("/api/rules/matches")).json()
    assert result["available"] is False and result["counts"] == {}


async def test_batch_scan_counts_shared_rules_without_personal_memories(env):
    async with env["sessions"]() as db:
        await insert_rule(db, {
            "name": "private_torque", "trigger": "on_write", "tier": "regex",
            "config": {"pattern": "contact"}, "action": "flag", "layer": "user",
            "owner_id": "alice", "priority": 5, "enabled": True,
        }, tenant_id=TENANT)
    await env["seed"]("Project contact is alice@example.com", scope="project")
    await env["seed"]("Private contact is alice@example.com", scope="user")
    await env["seed"]("Organization contact is bob@example.com", scope="organizational", owner="admin")
    env["act_as"]("admin", "admin")
    response = await env["http"].post("/api/rules/scan")
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    status = await env["http"].get(f"/api/rules/scan/{job_id}")
    assert status.status_code == 200, status.text
    assert status.json()["status"] == "completed", status.json()
    assert status.json()["scanned"] == 2
    assert status.json()["counts"]["pii_scan"] == 2
    assert "private_torque" not in status.json()["counts"]
    matches = (await env["http"].get("/api/rules/matches")).json()
    assert matches["available"] is True and matches["counts"]["pii_scan"] == 2
    env["act_as"]("alice")
    assert (await env["http"].get(f"/api/rules/scan/{job_id}")).status_code == 403
    env["act_as"]("bob", "admin")
    assert (await env["http"].get(f"/api/rules/scan/{job_id}")).status_code == 404


async def test_embedding_draft_uses_write_similarity_without_persisting(env, monkeypatch):
    from src import routes

    embedding = MockEmbeddingService()
    monkeypatch.setattr(routes, "_cached_embedding_service", lambda _url: embedding)
    await env["seed"]("Calibration torque is 17 Nm", scope="project")
    async with env["sessions"]() as db:
        await insert_rule(db, {
            "name": "similar_torque", "trigger": "on_write", "tier": "embedding",
            "config": {"threshold": 0.5}, "action": "block", "layer": "user",
            "owner_id": "alice", "priority": 5, "enabled": True,
        }, tenant_id=TENANT)
        before = (await db.execute(select(func.count()).select_from(MemoryNode).where(
            MemoryNode.tenant_id == TENANT,
        ))).scalar_one()
    sample = "Calibration torque is 18 Nm"
    preview = await env["http"].post("/api/rules/test", json={
        "tier": "embedding", "sample": sample, "scope": "project",
        "threshold": 0.5, "action": "block",
    })
    assert preview.status_code == 200, preview.text
    assert preview.json()["matched"] is True
    assert preview.json()["score"] >= 0.5
    async with env["sessions"]() as db:
        after = (await db.execute(select(func.count()).select_from(MemoryNode).where(
            MemoryNode.tenant_id == TENANT,
        ))).scalar_one()
        assert after == before
        created, result = await create_memory(MemoryNodeCreate(
            content=sample, scope="project", scope_id="atlas-p", owner_id="alice",
            actor_id="alice-agent", weight=0.7,
        ), db, embedding, tenant_id=TENANT, force=True)
        assert created is None and result["matched_rules"] == ["similar_torque"]
        await db.rollback()
    env["act_as"]("admin", "admin")
    assert (await env["http"].post("/api/rules/test", json={
        "tier": "embedding", "sample": sample, "scope": "user",
        "threshold": 0.5, "action": "flag",
    })).status_code == 403
