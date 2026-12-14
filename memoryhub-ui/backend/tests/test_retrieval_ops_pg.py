"""Saved retrieval checks and operational privacy against PostgreSQL."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from memoryhub_core.models.agent_owner import AgentOwner
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.retrieval_ops import BackgroundJob, RetrievalCheckRun, SavedRetrievalQuery, SearchRunSample
from sqlalchemy import func, select

from tests.test_admin_privacy_pg import database  # noqa: F401 - required by sp
from tests.test_search_pg import sp  # noqa: F401 - shared PostgreSQL fixture

TENANT = "tenant-search"


@pytest.fixture
async def ops(sp):  # noqa: F811
    async with sp["sessions"]() as db:
        for model in (RetrievalCheckRun, BackgroundJob, SavedRetrievalQuery, SearchRunSample):
            await db.execute(model.__table__.delete().where(model.tenant_id == TENANT))
        await db.commit()
    return sp


async def _save(ops, *, expected=None, visibility="private", project=None, scope=None):
    body = {
        "name": "Beacon check",
        "request": {"query": "lighthouse beacon", "max_results": 20, **({"scope": scope} if scope else {})},
        "expected": expected or [],
        "visibility": visibility,
        "project": project,
    }
    response = await ops["http"].post("/api/saved-queries", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def test_saved_check_uses_shared_search_and_runs_can_be_compared(ops):
    memory = await ops["seed"]("lighthouse beacon calibration for kite")
    check_id = await _save(ops, expected=[str(memory.id)])
    first = await ops["http"].post("/api/checks/run", params={"ids": check_id})
    assert first.status_code == 200, first.text
    assert first.json()["summary"]["recall"] == 1
    assert str(memory.id) in first.json()["results"][0]["returned"]

    changed = await ops["http"].patch(
        f"/api/saved-queries/{check_id}",
        json={
            "request": {"query": "lighthouse beacon", "scope": "organizational", "max_results": 20},
        },
    )
    assert changed.status_code == 200, changed.text
    second = await ops["http"].post("/api/checks/run", params={"ids": check_id})
    assert second.status_code == 200, second.text
    assert second.json()["summary"]["recall"] == 0
    overview = (await ops["http"].get("/api/checks")).json()
    assert [run["id"] for run in overview["runs"]] == [second.json()["id"], first.json()["id"]]
    earlier = (await ops["http"].get(f"/api/checks/runs/{first.json()['id']}")).json()
    assert earlier["summary"]["recall"] == 1
    jobs = (await ops["http"].get("/api/operations")).json()
    assert len(jobs["items"]) == 2
    assert all(job["status"] == "ok" for job in jobs["items"])
    assert sum(day["ok"] for day in jobs["by_day"]) == 2
    same_run = (
        await ops["http"].get("/api/operations", params={"correlation_id": jobs["items"][0]["correlation_id"]})
    ).json()
    assert [job["id"] for job in same_run["items"]] == [jobs["items"][0]["id"]]


async def test_saved_browse_filters_are_private_and_separate_from_retrieval_checks(ops):
    blank = await ops["http"].post("/api/browse/saved-queries", json={"name": "  ", "filters": {}})
    assert blank.status_code == 422
    response = await ops["http"].post("/api/browse/saved-queries", json={
        "name": "My project notes",
        "filters": {"tab": "current", "mode": "semantic", "q": "lighthouse", "project": "atlas-p"},
    })
    assert response.status_code == 201, response.text
    item = response.json()
    query_id = item["id"]
    assert item["filters"]["mode"] == "semantic"
    listed = (await ops["http"].get("/api/browse/saved-queries")).json()["items"]
    assert [row["id"] for row in listed] == [query_id]
    assert (await ops["http"].get("/api/saved-queries")).json()["items"] == []
    wrong_surface = await ops["http"].patch(f"/api/saved-queries/{query_id}", json={"name": "Wrong surface"})
    assert wrong_surface.status_code == 404

    ops["act_as"]("bob")
    assert (await ops["http"].get("/api/browse/saved-queries")).json()["items"] == []
    stolen = await ops["http"].patch(f"/api/browse/saved-queries/{query_id}", json={"name": "Stolen"})
    assert stolen.status_code == 404
    ops["act_as"]("root")
    assert (await ops["http"].get("/api/browse/saved-queries")).json()["items"] == []
    rejected = await ops["http"].post("/api/browse/saved-queries", json={
        "name": "Actor filter", "filters": {"actor": ["alice"]},
    })
    assert rejected.status_code == 403

    ops["act_as"]("alice")
    renamed = await ops["http"].patch(f"/api/browse/saved-queries/{query_id}", json={"name": "Renamed"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Renamed"
    assert (await ops["http"].delete(f"/api/browse/saved-queries/{query_id}")).status_code == 204
    assert (await ops["http"].get("/api/browse/saved-queries")).json()["items"] == []


async def test_saved_browse_audit_failure_rolls_back_insert(ops):
    from memoryhub_core.services import saved_browse

    def broken_audit(db, **kwargs):
        db.add(AuditLog(
            event_type=None, actor_id="alice", driver_id="alice", scope="session", owner_id="alice",
            decision="allowed", tenant_id=TENANT,
        ))

    with patch.object(saved_browse, "stage_event", side_effect=broken_audit):
        with pytest.raises(Exception, match="not-null|NotNullViolation|NOT NULL"):
            await ops["http"].post("/api/browse/saved-queries", json={"name": "Atomic", "filters": {}})
    assert (await ops["http"].get("/api/browse/saved-queries")).json()["items"] == []


async def test_personal_checks_and_search_health_are_invisible_to_another_person_and_admin(ops):
    memory = await ops["seed"]("lighthouse beacon calibration", scope="user")
    check_id = await _save(ops, expected=[str(memory.id)])
    await ops["search"](query="lighthouse beacon")
    own_health = (await ops["http"].get("/api/search/health", params={"days": 7})).json()
    assert own_health["runs"] == 1
    assert own_health["stages"]

    for principal in ("bob", "root"):
        ops["act_as"](principal)
        checks = (await ops["http"].get("/api/checks")).json()
        assert checks["checks"] == []
        assert (await ops["http"].get(f"/api/checks/runs/{uuid.uuid4()}")).status_code == 404
        health = (await ops["http"].get("/api/search/health", params={"days": 7})).json()
        assert health["runs"] == 0
        assert check_id not in str(checks)


async def test_admin_health_counts_only_service_samples_and_own_runs(ops):
    await ops["seed"]("lighthouse beacon calibration")
    await ops["search"](query="lighthouse beacon")
    async with ops["sessions"]() as db:
        db.add(
            SearchRunSample(
                tenant_id=TENANT,
                owner_id="indexer-service",
                actor_kind="service",
                source="mcp",
                status="ok",
                retrieval="vector",
                rerank="on",
                total_ms=20,
                stages_ms={"retrieval": 15, "recheck": 5},
                cuts={"limit": 2},
                matched=4,
                returned=2,
                tokens=100,
            )
        )
        db.add(
            SearchRunSample(
                tenant_id="another-tenant",
                owner_id="indexer-service",
                actor_kind="service",
                source="mcp",
                status="ok",
                retrieval="vector",
                rerank="on",
                total_ms=1000,
                stages_ms={"retrieval": 1000},
                cuts={"limit": 100},
                matched=100,
                returned=0,
                tokens=0,
            )
        )
        await db.commit()
    ops["act_as"]("root")
    health = (await ops["http"].get("/api/search/health", params={"days": 7})).json()
    assert health["runs"] == 1
    assert health["latency"]["p50"] == 20
    assert health["cut"]["limit"] == 0.5
    assert health["stages"][0]["p50"] in (5, 15)


async def test_agent_telemetry_separates_person_bound_from_unbound_service(ops):
    from memoryhub_core.services.retrieval_ops import record_agent_search_sample
    from memoryhub_core.services.search_trace import SearchTrace

    outcome = SimpleNamespace(retrieval="vector", used_reranker=False, total_matching=1, results=[])
    async with ops["sessions"]() as db:
        db.add(AgentOwner(tenant_id=TENANT, client_id="bound-agent", owner="alice"))
        await db.commit()
        for actor in ("bound-agent", "unbound-service"):
            await record_agent_search_sample(
                db,
                tenant_id=TENANT,
                actor_id=actor,
                identity_type="service",
                trace=SearchTrace(),
                outcome=outcome,
                returned=1,
                total_ms=12,
                tokens=9,
            )
    ops["act_as"]("root")
    admin = (await ops["http"].get("/api/search/health", params={"days": 7})).json()
    assert admin["runs"] == 1
    ops["act_as"]("alice")
    person = (await ops["http"].get("/api/search/health", params={"days": 7})).json()
    assert person["runs"] == 1
    async with ops["sessions"]() as db:
        await db.delete(await db.get(AgentOwner, (TENANT, "bound-agent")))
        await db.commit()


async def test_job_series_filters_personal_activity_before_aggregation(ops):
    async with ops["sessions"]() as db:
        db.add(BackgroundJob(tenant_id=TENANT, owner_id="alice", actor_kind="human",
                             kind="retrieval_checks", label="Private", status="failed", trigger="manual"))
        db.add(BackgroundJob(tenant_id=TENANT, owner_id="unbound-service", actor_kind="service",
                             kind="retrieval_checks", label="Service", status="ok", trigger="manual"))
        await db.commit()
    ops["act_as"]("root")
    admin = (await ops["http"].get("/api/operations")).json()
    assert sum(day["ok"] + day["failed"] for day in admin["by_day"]) == 1
    assert admin["by_day"][0]["failed"] == 0
    ops["act_as"]("alice")
    person = (await ops["http"].get("/api/operations")).json()
    assert sum(day["ok"] + day["failed"] for day in person["by_day"]) == 1
    assert person["by_day"][0]["failed"] == 1


async def test_audit_failure_rolls_back_saved_check(ops):
    from memoryhub_core.services import retrieval_ops

    def broken_audit(db, **kwargs):
        db.add(
            AuditLog(
                event_type=None,
                actor_id="alice",
                driver_id="alice",
                scope="session",
                owner_id="alice",
                decision="allowed",
                tenant_id=TENANT,
            )
        )

    with patch.object(retrieval_ops, "stage_event", side_effect=broken_audit):
        with pytest.raises(Exception, match="not-null|NotNullViolation|NOT NULL"):
            await _save(ops)
    async with ops["sessions"]() as db:
        count = (
            await db.execute(
                select(func.count()).select_from(SavedRetrievalQuery).where(SavedRetrievalQuery.tenant_id == TENANT)
            )
        ).scalar_one()
        assert count == 0


async def test_failed_job_keeps_a_sanitized_error_and_can_retry(ops):
    from memoryhub_core.services import retrieval_ops

    memory = await ops["seed"]("lighthouse beacon calibration")
    check_id = await _save(ops, expected=[str(memory.id)])
    with patch.object(retrieval_ops, "run_search", side_effect=RuntimeError("private query text")):
        with pytest.raises(RuntimeError, match="private query text"):
            await ops["http"].post("/api/checks/run", params={"ids": check_id})
    failed = (await ops["http"].get("/api/operations", params={"status": "failed"})).json()
    assert len(failed["items"]) == 1
    job = failed["items"][0]
    assert job["error"] == "RuntimeError"
    assert "private query text" not in str(job)
    assert (await ops["http"].post(f"/api/operations/{job['id']}/retry")).status_code == 200
    all_jobs = (await ops["http"].get("/api/operations")).json()["items"]
    assert len(all_jobs) == 2
    assert all_jobs[0]["retry_of"] == job["id"]
    assert all_jobs[0]["correlation_id"] == job["correlation_id"]


async def test_component_health_is_admin_only_and_isolates_failures_and_personal_jobs(ops, monkeypatch):
    from src import component_health

    async def remote(key, name, _url):
        return component_health._item(key, name, "down" if key == "mcp" else "healthy")

    async def model(key, name, configured, _call):
        return component_health._item(key, name, "down" if configured else "not_configured")

    monkeypatch.setattr(component_health, "_http_component", remote)
    monkeypatch.setattr(component_health, "_model_component", model)
    async with ops["sessions"]() as db:
        for owner, kind, status in (("alice", "human", "failed"), ("ingest", "service", "ok")):
            db.add(BackgroundJob(tenant_id=TENANT, owner_id=owner, actor_kind=kind,
                                 kind="retrieval_checks", label="Check", status=status,
                                 trigger="manual", started_at=datetime.now(UTC)))
        await db.commit()

    ops["act_as"]("alice")
    assert (await ops["http"].get("/api/operations/component-health")).status_code == 403
    ops["act_as"]("root")
    response = await ops["http"].get("/api/operations/component-health")
    assert response.status_code == 200, response.text
    items = {item["key"]: item for item in response.json()["items"]}
    assert items["database"]["status"] == "healthy"
    assert items["mcp"]["status"] == "down"
    assert items["auth"]["status"] == "healthy"
    assert items["jobs"]["status"] == "healthy"
    assert "0 failed" in items["jobs"]["detail"]
