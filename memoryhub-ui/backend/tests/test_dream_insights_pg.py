# ruff: noqa: F811 - shared fixtures are imported from test_admin_privacy_pg
"""Dashboard Dreaming reviews only readable memories and commits decisions."""

from datetime import UTC, datetime, timedelta

import pytest
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.knowledge import DreamRun, DreamSchedule
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.user_prefs import TenantSettings, UserPreference
from memoryhub_core.services.dream_insights import run_due
from memoryhub_core.services.embeddings import MockEmbeddingService
from sqlalchemy import delete, event, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_admin_privacy_pg import TENANT, database, env  # noqa: F401


@pytest.fixture
async def dreams_env(env):
    async def clean():
        async with env["sessions"]() as db:
            for model in (DreamRun, DreamSchedule, TenantSettings, UserPreference):
                await db.execute(delete(model).where(model.tenant_id == TENANT))
            await db.commit()

    await clean()
    yield env
    await clean()


async def test_runs_are_private_and_respect_personal_opt_out(dreams_env):
    http, act_as = dreams_env["http"], dreams_env["act_as"]
    await dreams_env["seed"]("Alice prefers metric bolts", scope="user", owner="alice", actor="alice")
    await dreams_env["seed"]("Atlas uses metric bolts", scope="project")
    created = await http.post("/api/dreams/run")
    assert created.status_code == 200, created.text
    assert created.json()["reviewed"] == 2
    assert (await http.get("/api/dreams")).json()["last"]["id"] == created.json()["id"]
    act_as("carol")
    assert (await http.get("/api/dreams")).json()["last"] is None
    assert (await http.post("/api/dreams/run")).json()["reviewed"] == 1
    act_as("admin", "admin")
    assert (await http.get("/api/dreams")).status_code == 403
    assert (await http.post("/api/dreams/run")).status_code == 403
    act_as("alice")
    disabled = await http.patch("/api/me/prefs", json={"dreaming": {"enabled": False}})
    assert disabled.status_code == 200, disabled.text
    assert (await http.post("/api/dreams/run")).status_code == 403


async def test_schedule_and_tenant_policy_are_read_on_each_request(dreams_env):
    http = dreams_env["http"]
    saved = await http.put("/api/dreams/settings", json={"schedule": "nightly", "window": "07:30"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["schedule"] == "nightly"
    async with dreams_env["sessions"]() as db:
        db.add(TenantSettings(tenant_id=TENANT, values={"curation": {"dreaming_schedule": "Weekly 06:00"}}))
        await db.commit()
    assert (await http.get("/api/dreams")).json()["settings"]["schedule"] == "weekly"
    assert (await http.put("/api/dreams/settings", json={"schedule": "nightly"})).status_code == 422


async def test_fading_decision_versions_memory_and_audit_together(dreams_env):
    http = dreams_env["http"]
    note = await dreams_env["seed"]("Old maintenance policy", scope="user", owner="alice", actor="alice",
                                    weight=0.9)
    async with dreams_env["sessions"]() as db:
        await db.execute(update(MemoryNode).where(MemoryNode.id == note.id)
                         .values(updated_at=datetime.now(UTC) - timedelta(days=120)))
        await db.commit()
    created = await http.post("/api/dreams/run")
    assert created.status_code == 200, created.text
    fading = next(item for item in created.json()["insights"] if item["kind"] == "fading")
    decided = await http.post(f'/api/dreams/{created.json()["id"]}/insights/{fading["id"]}',
                              json={"decision": "accept"})
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "accepted"
    async with dreams_env["sessions"]() as db:
        rows = (await db.execute(select(MemoryNode).where(
            MemoryNode.logical_id == note.logical_id, MemoryNode.is_current.is_(True),
        ))).scalars().all()
        assert len(rows) == 1 and rows[0].weight < note.weight
        run = (await db.execute(select(DreamRun).where(DreamRun.id == created.json()["id"]))).scalar_one()
        assert next(item for item in run.insights if item["id"] == fading["id"])["status"] == "accepted"
        events = (await db.execute(select(AuditLog).where(
            AuditLog.tenant_id == TENANT, AuditLog.event_type == "dream.insight_decided",
        ))).scalars().all()
        assert len(events) == 1


async def test_personal_fade_period_applies_only_to_own_memories(dreams_env):
    http = dreams_env["http"]
    personal = await dreams_env["seed"]("Old personal calibration", scope="user", owner="alice", actor="alice",
                                         weight=0.9)
    shared = await dreams_env["seed"]("Old shared calibration", scope="project", weight=0.9)
    async with dreams_env["sessions"]() as db:
        await db.execute(update(MemoryNode).where(MemoryNode.id.in_([personal.id, shared.id]))
                         .values(updated_at=datetime.now(UTC) - timedelta(days=15)))
        await db.commit()
    updated = await http.patch("/api/me/prefs", json={"dreaming": {"fade_after_days": 14}})
    assert updated.status_code == 200, updated.text
    created = await http.post("/api/dreams/run")
    assert created.status_code == 200, created.text
    faded = {memory["id"] for insight in created.json()["insights"] if insight["kind"] == "fading"
             for memory in insight["memories"]}
    assert str(personal.id) in faded
    assert str(shared.id) not in faded
    updated = await http.patch("/api/me/prefs", json={"dreaming": {"fade_after_days": 30}})
    assert updated.status_code == 200, updated.text
    again = await http.post("/api/dreams/run")
    assert again.status_code == 200, again.text
    assert all(str(personal.id) not in [memory["id"] for memory in insight["memories"]]
               for insight in again.json()["insights"] if insight["kind"] == "fading")


async def test_failed_decision_audit_rolls_back_fading_and_status(dreams_env):
    http = dreams_env["http"]
    note = await dreams_env["seed"]("Aging calibration note", scope="user", owner="alice", actor="alice",
                                    weight=0.9)
    async with dreams_env["sessions"]() as db:
        await db.execute(update(MemoryNode).where(MemoryNode.id == note.id)
                         .values(updated_at=datetime.now(UTC) - timedelta(days=120)))
        await db.commit()
    created = (await http.post("/api/dreams/run")).json()
    fading = next(item for item in created["insights"] if item["kind"] == "fading")

    def reject_audit(session, _flush_context, _instances):
        if any(isinstance(row, AuditLog) and row.event_type == "memory.update"
               for row in session.new):
            raise RuntimeError("audit failed")

    event.listen(AsyncSession.sync_session_class, "before_flush", reject_audit)
    try:
        with pytest.raises(RuntimeError, match="audit failed"):
            await http.post(f'/api/dreams/{created["id"]}/insights/{fading["id"]}',
                            json={"decision": "accept"})
    finally:
        event.remove(AsyncSession.sync_session_class, "before_flush", reject_audit)
    async with dreams_env["sessions"]() as db:
        rows = (await db.execute(select(MemoryNode).where(MemoryNode.logical_id == note.logical_id))).scalars().all()
        assert len(rows) == 1 and rows[0].is_current and rows[0].weight == note.weight
        run = (await db.execute(select(DreamRun).where(DreamRun.id == created["id"]))).scalar_one()
        assert next(item for item in run.insights if item["id"] == fading["id"])["status"] == "proposed"


async def test_theme_acceptance_uses_normal_curation_and_keeps_provenance(dreams_env):
    http = dreams_env["http"]
    async with dreams_env["sessions"]() as db:
        db.add(TenantSettings(tenant_id=TENANT, values={"curation": {"size_trigger_records": 3}}))
        await db.commit()
    for text in ("Atlas motor is calibrated", "Atlas sensor is stable", "Atlas torque is limited"):
        note = await dreams_env["seed"](text, scope="project")
        async with dreams_env["sessions"]() as db:
            await db.execute(update(MemoryNode).where(MemoryNode.id == note.id).values(domains=["Atlas"]))
            await db.commit()
    created = await http.post("/api/dreams/run")
    assert created.status_code == 200, created.text
    theme = next(item for item in created.json()["insights"] if item["kind"] == "themes")
    decided = await http.post(f'/api/dreams/{created.json()["id"]}/insights/{theme["id"]}',
                              json={"decision": "accept", "content": "Atlas calibration summary"})
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "accepted" and decided.json()["result"]
    async with dreams_env["sessions"]() as db:
        node = (await db.execute(select(MemoryNode).where(
            MemoryNode.id == decided.json()["result"],
        ))).scalar_one()
        assert node.scope == "user" and node.source == "dreaming"
        assert node.content == "Atlas calibration summary"
        assert len(node.metadata_["source_memory_ids"]) == 3


async def test_tenant_size_trigger_controls_the_next_dreaming_run(dreams_env):
    http = dreams_env["http"]
    async with dreams_env["sessions"]() as db:
        db.add(TenantSettings(tenant_id=TENANT, values={"curation": {"size_trigger_records": 4}}))
        await db.commit()
    for index in range(3):
        note = await dreams_env["seed"](f"Atlas calibration fact {index}", scope="project")
        async with dreams_env["sessions"]() as db:
            await db.execute(update(MemoryNode).where(MemoryNode.id == note.id).values(domains=["Atlas"]))
            await db.commit()
    before = await http.post("/api/dreams/run")
    assert before.status_code == 200, before.text
    assert all(item["kind"] != "themes" for item in before.json()["insights"])

    async with dreams_env["sessions"]() as db:
        row = await db.get(TenantSettings, TENANT)
        row.values = {"curation": {"size_trigger_records": 3}}
        await db.commit()
    after = await http.post("/api/dreams/run")
    assert after.status_code == 200, after.text
    assert any(item["kind"] == "themes" for item in after.json()["insights"])


async def test_due_schedule_runs_once_and_reschedules_under_database_lock(dreams_env):
    http = dreams_env["http"]
    response = await http.put("/api/dreams/settings", json={"schedule": "nightly", "window": "06:00"})
    assert response.status_code == 200, response.text
    async with dreams_env["sessions"]() as db:
        row = (await db.execute(select(DreamSchedule).where(DreamSchedule.tenant_id == TENANT,
                                                           DreamSchedule.user_id == "alice"))).scalar_one()
        due = row.next_due_at
        assert due is not None
    at = due + timedelta(seconds=1)
    async with dreams_env["sessions"]() as db:
        first = await run_due(db, allowed_users={"alice"}, embedding=MockEmbeddingService(), now=at)
    assert len(first) == 1 and first[0]["trigger"] == "scheduled"
    async with dreams_env["sessions"]() as db:
        second = await run_due(db, allowed_users={"alice"}, embedding=MockEmbeddingService(), now=at)
        row = (await db.execute(select(DreamSchedule).where(DreamSchedule.tenant_id == TENANT,
                                                           DreamSchedule.user_id == "alice"))).scalar_one()
        assert row.last_run_at is not None and row.next_due_at > row.last_run_at
    assert second == []


async def test_due_schedule_respects_personal_opt_out(dreams_env):
    http = dreams_env["http"]
    assert (await http.put("/api/dreams/settings", json={"schedule": "nightly"})).status_code == 200
    assert (await http.patch("/api/me/prefs", json={"dreaming": {"enabled": False}})).status_code == 200
    async with dreams_env["sessions"]() as db:
        row = (await db.execute(select(DreamSchedule).where(DreamSchedule.tenant_id == TENANT,
                                                           DreamSchedule.user_id == "alice"))).scalar_one()
        at = row.next_due_at + timedelta(seconds=1)
    async with dreams_env["sessions"]() as db:
        assert await run_due(db, allowed_users={"alice"}, embedding=MockEmbeddingService(), now=at) == []
        row = (await db.execute(select(DreamSchedule).where(DreamSchedule.tenant_id == TENANT,
                                                           DreamSchedule.user_id == "alice"))).scalar_one()
        assert row.next_due_at > at


async def test_due_schedule_keeps_due_time_when_user_is_not_in_bootstrap_lists(dreams_env):
    http = dreams_env["http"]
    assert (await http.put("/api/dreams/settings", json={"schedule": "nightly"})).status_code == 200
    async with dreams_env["sessions"]() as db:
        row = (await db.execute(select(DreamSchedule).where(DreamSchedule.tenant_id == TENANT,
                                                           DreamSchedule.user_id == "alice"))).scalar_one()
        due = row.next_due_at
        assert due is not None
    async with dreams_env["sessions"]() as db:
        assert await run_due(db, allowed_users=set(), embedding=MockEmbeddingService(),
                             now=due + timedelta(seconds=1)) == []
    async with dreams_env["sessions"]() as db:
        row = (await db.execute(select(DreamSchedule).where(DreamSchedule.tenant_id == TENANT,
                                                           DreamSchedule.user_id == "alice"))).scalar_one()
        assert row.next_due_at == due

    async def allow_current_user(tenant_id: str, username: str) -> bool:
        return tenant_id == TENANT and username == "alice"

    async with dreams_env["sessions"]() as db:
        completed = await run_due(
            db, allowed_users=set(), eligible=allow_current_user,
            embedding=MockEmbeddingService(), now=due + timedelta(seconds=1),
        )
        assert len(completed) == 1
