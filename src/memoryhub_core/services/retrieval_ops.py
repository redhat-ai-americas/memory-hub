"""Saved retrieval checks and operational records over the shared search path."""

from __future__ import annotations

import logging
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from statistics import median
from time import perf_counter
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.agent_owner import AgentOwner
from memoryhub_core.models.retrieval_ops import BackgroundJob, RetrievalCheckRun, SavedRetrievalQuery, SearchRunSample
from memoryhub_core.queries import retrieval_ops as operations_queries
from memoryhub_core.queries import search as search_queries
from memoryhub_core.services.audit import stage_event
from memoryhub_core.services.search import (
    SearchOptions,
    apply_index_mode,
    human_search_grants,
    run_search,
    split_branches,
)
from memoryhub_core.services.search_trace import SearchTrace

logger = logging.getLogger(__name__)


class CheckNotFoundError(LookupError):
    """The caller cannot access this saved check or run."""


class CheckAccessError(PermissionError):
    """The caller cannot create or change this check."""


class CheckValidationError(ValueError):
    """A saved check has invalid or inaccessible inputs."""


def _audit(
    db: AsyncSession,
    access: Access,
    event_type: str,
    *,
    check_id: uuid.UUID | None = None,
    scope: str = "session",
) -> None:
    stage_event(
        db,
        actor_id=access.principal.username,
        tenant_id=access.principal.tenant_id,
        event_type=event_type,
        scope=scope,
        owner_id=access.principal.username,
        metadata={"check_id": str(check_id)} if check_id else None,
    )


async def _validate(
    db: AsyncSession,
    access: Access,
    *,
    name: str,
    request: dict,
    options: SearchOptions,
    expected: list[uuid.UUID],
    visibility: str,
    project: str | None,
) -> None:
    if not name.strip() or len(name.strip()) > 255 or len(request.get("query", "")) > 8000:
        raise CheckValidationError("Invalid check name or query")
    try:
        options.validate()
    except ValueError as exc:
        raise CheckValidationError(str(exc)) from exc
    if visibility not in {"private", "project"} or (visibility == "project") != bool(project):
        raise CheckValidationError("Invalid check visibility")
    if visibility == "project" and project not in access.human_projects | access.human_project_admins:
        raise CheckAccessError("Project membership required")
    if access.principal.role == "admin" and options.owner_id:
        raise CheckAccessError("Per-person search filters are unavailable to admins")
    if access.principal.role == "user" and options.owner_id and options.owner_id not in access.identities:
        raise CheckAccessError("Identity unavailable")
    if len(expected) > 100 or len(set(expected)) != len(expected):
        raise CheckValidationError("Expected memories must be unique and at most 100")
    if expected:
        readable = await search_queries.readable(db, access, expected)
        if len(readable) != len(expected):
            raise CheckAccessError("Expected memory unavailable")
        if visibility == "project" and any(
            row.scope != "project" or row.scope_id != project for row in readable.values()
        ):
            raise CheckAccessError("Shared checks may expect only memories from their project")
    await human_search_grants(db, access, request.get("project"))


async def save_query(
    db: AsyncSession,
    access: Access,
    *,
    name: str,
    request: dict,
    options: SearchOptions,
    expected: list[uuid.UUID],
    visibility="private",
    project: str | None = None,
    check_id: uuid.UUID | None = None,
) -> SavedRetrievalQuery:
    """Create or update a check and its audit row in one transaction."""
    await _validate(
        db,
        access,
        name=name,
        request=request,
        options=options,
        expected=expected,
        visibility=visibility,
        project=project,
    )
    try:
        if check_id is None:
            row = SavedRetrievalQuery(
                id=uuid.uuid4(),
                tenant_id=access.principal.tenant_id,
                owner_id=access.principal.username,
                name=name.strip(),
                visibility=visibility,
                project_id=project,
                request=request,
                options=asdict(options),
                expected_ids=[str(item) for item in expected],
            )
            db.add(row)
            event_type = "retrieval.check_saved"
        else:
            row = await operations_queries.check_by_id(db, access, check_id, lock=True)
            if row is None:
                raise CheckNotFoundError(check_id)
            if row.owner_id != access.principal.username:
                raise CheckAccessError("Only the creator can change a check")
            row.name, row.visibility, row.project_id = name.strip(), visibility, project
            row.request, row.options = request, asdict(options)
            row.expected_ids = [str(item) for item in expected]
            row.updated_at = datetime.now(UTC)
            event_type = "retrieval.check_updated"
        _audit(db, access, event_type, check_id=row.id, scope="project" if row.visibility == "project" else "session")
        await db.commit()
        await db.refresh(row)
        return row
    except Exception:
        await db.rollback()
        raise


async def delete_query(db: AsyncSession, access: Access, check_id: uuid.UUID) -> None:
    try:
        row = await operations_queries.check_by_id(db, access, check_id, lock=True)
        if row is None:
            raise CheckNotFoundError(check_id)
        if row.owner_id != access.principal.username:
            raise CheckAccessError("Only the creator can delete a check")
        await db.delete(row)
        _audit(
            db,
            access,
            "retrieval.check_deleted",
            check_id=check_id,
            scope="project" if row.visibility == "project" else "session",
        )
        await db.commit()
    except Exception:
        await db.rollback()
        raise


def _summary(results: list[dict]) -> dict:
    count = len(results)
    if not count:
        return {"checks": 0, "hit_rate": 0, "recall": 0, "precision": 0, "mrr": 0, "p50_ms": 0, "failing": 0}
    return {
        "checks": count,
        "hit_rate": sum(bool(row["metrics"]["hit"]) for row in results) / count,
        "recall": sum(row["metrics"]["recall"] for row in results) / count,
        "precision": sum(row["metrics"]["precision"] for row in results) / count,
        "mrr": sum(row["metrics"]["mrr"] for row in results) / count,
        "p50_ms": median(row["total_ms"] for row in results),
        "failing": sum(row["metrics"]["recall"] < 1 for row in results),
    }


async def _run_one(
    db: AsyncSession,
    access: Access,
    row: SavedRetrievalQuery,
    embedding: Any,
    reranker: Any,
) -> tuple[dict, SearchRunSample]:
    options = SearchOptions(**row.options)
    grants = await human_search_grants(db, access, row.request.get("project"))
    trace = SearchTrace()
    started = perf_counter()
    outcome = await run_search(db, embedding, options, grants, reranker=reranker, trace=trace, keyword_fallback=True)
    ranked = apply_index_mode(outcome.results, options.mode)
    recheck_started = perf_counter()
    allowed = await search_queries.readable(db, access, [item.id for item, _ in ranked])
    visible = [(item, score) for item, score in ranked if item.id in allowed]
    top, nested = split_branches(visible, bool(row.request.get("include_branches")))
    offset = int(row.request.get("offset", 0))
    page_size = int(row.request.get("max_results", 10))
    page = top[offset : offset + page_size]
    returned = [str(item.id) for item, _ in page]
    if row.request.get("include_branches"):
        returned += [str(item.id) for parent, _ in page for item, _ in nested.get(str(parent.id), [])]
    trace.stage_ms["recheck"] = round((perf_counter() - recheck_started) * 1000, 3)
    elapsed = round((perf_counter() - started) * 1000, 3)
    expected = list(row.expected_ids)
    ranks = {memory_id: i for i, memory_id in enumerate(returned, start=1)}
    found = [memory_id for memory_id in expected if memory_id in ranks]
    first_rank = min((ranks[memory_id] for memory_id in found), default=None)
    metrics = {
        "expected": len(expected),
        "found": len(found),
        "hit": bool(found),
        "recall": len(found) / len(expected) if expected else 0,
        "precision": len(found) / len(returned) if returned else 0,
        "mrr": 1 / first_rank if first_rank else 0,
        "first_rank": first_rank,
    }
    rank_order = {str(memory_id): i for i, memory_id in enumerate(trace.order, start=1)}
    missing = [
        {
            "id": memory_id,
            "found": False,
            "stage": "limit" if memory_id in rank_order and rank_order[memory_id] > options.max_results else "missing",
            "detail": "Outside the result limit"
            if memory_id in rank_order and rank_order[memory_id] > options.max_results
            else "Not returned by this search",
        }
        for memory_id in expected
        if memory_id not in ranks
    ]
    cuts = {
        "filters": max(0, trace.pool - len(trace.order)),
        "limit": max(0, len(trace.order) - len(outcome.results)),
        "rbac": max(0, len(ranked) - len(visible)),
        "weight": 0,
        "budget": 0,
    }
    result = {
        "query_id": str(row.id),
        "name": row.name,
        "returned": returned,
        "metrics": metrics,
        "missing": missing,
        "total_ms": elapsed,
        "funnel": [{"key": key, "count": count} for key, count in cuts.items()],
    }
    sample = SearchRunSample(
        tenant_id=access.principal.tenant_id,
        owner_id=access.principal.username,
        actor_kind="human",
        source="check",
        status="ok",
        retrieval=outcome.retrieval,
        rerank="on" if trace.reranked else "off",
        total_ms=elapsed,
        stages_ms=trace.stage_ms,
        cuts=cuts,
        matched=outcome.total_matching,
        returned=len(returned),
        tokens=0,
    )
    return result, sample


async def run_checks(
    db: AsyncSession,
    access: Access,
    *,
    check_ids: list[uuid.UUID] | None,
    embedding: Any,
    reranker: Any = None,
    trigger="manual",
    retry_of: uuid.UUID | None = None,
    correlation_id: uuid.UUID | None = None,
    attempts: int = 1,
) -> RetrievalCheckRun:
    """Run visible checks using the shared Core search path, recording one job."""
    if check_ids is not None and (not check_ids or len(check_ids) > 50 or len(set(check_ids)) != len(check_ids)):
        raise CheckValidationError("Select between 1 and 50 unique checks")
    selected = []
    if check_ids is None:
        selected = [row for row in await operations_queries.checks(db, access) if row.expected_ids][:50]
    else:
        for check_id in check_ids:
            row = await operations_queries.check_by_id(db, access, check_id)
            if row is None:
                raise CheckNotFoundError(check_id)
            selected.append(row)
    if not selected:
        raise CheckValidationError("No checks to run")
    job = BackgroundJob(
        tenant_id=access.principal.tenant_id,
        owner_id=access.principal.username,
        actor_kind="human",
        kind="retrieval_checks",
        label="Retrieval checks",
        status="running",
        trigger=trigger,
        attempts=attempts,
        correlation_id=correlation_id or uuid.uuid4(),
        retry_of=retry_of,
        retryable=True,
        detail={"check_ids": [str(row.id) for row in selected]},
    )
    db.add(job)
    await db.commit()
    started = perf_counter()
    try:
        results, samples = [], []
        for row in selected:
            result, sample = await _run_one(db, access, row, embedding, reranker)
            results.append(result)
            samples.append(sample)
        duration = round((perf_counter() - started) * 1000, 3)
        run = RetrievalCheckRun(
            tenant_id=access.principal.tenant_id,
            owner_id=access.principal.username,
            visibility="private",
            project_id=None,
            job_id=job.id,
            trigger=trigger,
            duration_ms=duration,
            summary=_summary(results),
            results=results,
        )
        db.add_all([run, *samples])
        job.status, job.finished_at, job.duration_ms = "ok", datetime.now(UTC), duration
        _audit(db, access, "retrieval.check_run")
        await db.commit()
        await db.refresh(run)
        return run
    except Exception as exc:
        await db.rollback()
        failed = await operations_queries.visible_job_by_id(db, access, job.id, lock=True)
        if failed is not None:
            failed.status, failed.finished_at = "failed", datetime.now(UTC)
            failed.duration_ms = round((perf_counter() - started) * 1000, 3)
            failed.error_code = type(exc).__name__[:64]
            await db.commit()
        raise


async def run_view(
    db: AsyncSession,
    access: Access,
    row: RetrievalCheckRun,
    visible_checks: dict[str, SavedRetrievalQuery],
    *,
    details=False,
) -> dict:
    selected = [item for item in row.results if item["query_id"] in visible_checks]
    ids = {
        uuid.UUID(memory_id)
        for item in selected
        for memory_id in [*item["returned"], *(miss["id"] for miss in item["missing"])]
    }
    readable = await search_queries.readable(db, access, list(ids)) if ids else {}
    allowed = {str(memory_id) for memory_id in readable}
    results = [
        {
            **item,
            "query": visible_checks[item["query_id"]].request["query"],
            "returned": [memory_id for memory_id in item["returned"] if memory_id in allowed],
            "missing": [miss for miss in item["missing"] if miss["id"] in allowed],
        }
        for item in selected
    ]
    result = {
        "id": str(row.id),
        "started_at": row.started_at,
        "duration_ms": row.duration_ms,
        "trigger": row.trigger,
        "summary": _summary(results),
    }
    if details:
        result["results"] = results
    return result


def query_view(row: SavedRetrievalQuery, username: str, last: RetrievalCheckRun | None = None) -> dict:
    last_result = None
    if last:
        latest = next((item for item in last.results if item["query_id"] == str(row.id)), None)
        if latest:
            last_result = {**latest["metrics"], "at": last.started_at}
    return {
        "id": str(row.id),
        "owner": row.owner_id,
        "name": row.name,
        "request": row.request,
        "expected": row.expected_ids,
        "visibility": row.visibility,
        "project": row.project_id,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "last_result": last_result,
        "mine": row.owner_id == username,
        "is_check": bool(row.expected_ids),
    }


def job_view(row: BackgroundJob) -> dict:
    return {
        "id": str(row.id),
        "owner": row.owner_id,
        "kind": row.kind,
        "label": row.label,
        "status": row.status,
        "trigger": row.trigger,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "duration_ms": row.duration_ms,
        "attempts": row.attempts,
        "correlation_id": str(row.correlation_id),
        "retry_of": str(row.retry_of) if row.retry_of else None,
        "error": row.error_code,
        "retryable": row.retryable and row.status == "failed",
        "stale": row.status == "running" and (datetime.now(UTC) - row.started_at).total_seconds() > 3600,
        "detail": row.detail,
    }


async def record_search_sample(
    db: AsyncSession,
    access: Access,
    *,
    trace: SearchTrace,
    outcome: Any,
    source: str,
    returned: int,
    total_ms: float,
    rerank: str,
    cuts: dict[str, int],
    tokens: int = 0,
    recheck_ms: float = 0,
) -> None:
    """Best-effort numeric observation; a metrics failure never breaks search."""
    try:
        stages = {**trace.stage_ms, "recheck": round(recheck_ms, 3)}
        db.add(
            SearchRunSample(
                tenant_id=access.principal.tenant_id,
                owner_id=access.principal.username,
                actor_kind="human",
                source=source,
                status="ok",
                retrieval=outcome.retrieval,
                rerank=rerank,
                total_ms=total_ms,
                stages_ms=stages,
                cuts=cuts,
                matched=outcome.total_matching,
                returned=returned,
                tokens=tokens,
            )
        )
        await db.commit()
    except Exception:
        await db.rollback()
        logger.warning("Search telemetry could not be stored", exc_info=True)


async def record_agent_search_sample(
    db: AsyncSession,
    *,
    tenant_id: str,
    actor_id: str,
    identity_type: str,
    trace: SearchTrace,
    outcome: Any,
    returned: int,
    total_ms: float,
    tokens: int,
) -> None:
    """Store MCP search timings without exposing a person's agent to admins."""
    if not isinstance(db, AsyncSession):
        return
    try:
        binding = await db.get(AgentOwner, (tenant_id, actor_id))
        is_unbound_service = identity_type == "service" and binding is None
        db.add(
            SearchRunSample(
                tenant_id=tenant_id,
                owner_id=actor_id if is_unbound_service else binding.owner if binding else actor_id,
                actor_kind="service" if is_unbound_service else "human",
                source="mcp",
                status="ok",
                retrieval=outcome.retrieval,
                rerank="on" if outcome.used_reranker else "off",
                total_ms=round(total_ms, 3),
                stages_ms=trace.stage_ms,
                cuts={"limit": max(0, len(trace.order) - len(outcome.results))},
                matched=outcome.total_matching,
                returned=returned,
                tokens=tokens,
            )
        )
        await db.commit()
    except Exception:
        await db.rollback()
        logger.warning("MCP search telemetry could not be stored", exc_info=True)
