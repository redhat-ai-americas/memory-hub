"""Tenant and principal scoped retrieval checks, telemetry and job queries."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import Float, cast, func, or_, select, text, true
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.retrieval_ops import BackgroundJob, RetrievalCheckRun, SavedRetrievalQuery, SearchRunSample


def check_visibility(access: Access):
    username = access.principal.username
    projects = access.human_projects | access.human_project_admins
    if access.principal.role == "admin":
        return SavedRetrievalQuery.owner_id == username
    return or_(
        (SavedRetrievalQuery.visibility == "private") & (SavedRetrievalQuery.owner_id == username),
        (SavedRetrievalQuery.visibility == "project") & SavedRetrievalQuery.project_id.in_(projects),
    )


async def checks(db: AsyncSession, access: Access, *, surface: str = "search") -> list[SavedRetrievalQuery]:
    stmt = (
        select(SavedRetrievalQuery)
        .where(SavedRetrievalQuery.tenant_id == access.principal.tenant_id,
               SavedRetrievalQuery.surface == surface, check_visibility(access))
        .order_by(SavedRetrievalQuery.updated_at.desc(), SavedRetrievalQuery.id)
    )
    return list((await db.execute(stmt)).scalars())


async def check_by_id(
    db: AsyncSession, access: Access, check_id: uuid.UUID, *, lock=False, surface: str = "search"
) -> SavedRetrievalQuery | None:
    stmt = select(SavedRetrievalQuery).where(
        SavedRetrievalQuery.id == check_id,
        SavedRetrievalQuery.tenant_id == access.principal.tenant_id,
        SavedRetrievalQuery.surface == surface,
        check_visibility(access),
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def own_runs(db: AsyncSession, access: Access, *, limit=30) -> list[RetrievalCheckRun]:
    stmt = (
        select(RetrievalCheckRun)
        .where(
            RetrievalCheckRun.tenant_id == access.principal.tenant_id,
            RetrievalCheckRun.owner_id == access.principal.username,
        )
        .order_by(RetrievalCheckRun.started_at.desc(), RetrievalCheckRun.id.desc())
        .limit(limit)
    )
    return list((await db.execute(stmt)).scalars())


async def own_run_by_id(db: AsyncSession, access: Access, run_id: uuid.UUID) -> RetrievalCheckRun | None:
    stmt = select(RetrievalCheckRun).where(
        RetrievalCheckRun.id == run_id,
        RetrievalCheckRun.tenant_id == access.principal.tenant_id,
        RetrievalCheckRun.owner_id == access.principal.username,
    )
    return (await db.execute(stmt)).scalar_one_or_none()


def operational_visibility(model, access: Access):
    own = model.owner_id == access.principal.username
    return or_(own, model.actor_kind == "service") if access.principal.role == "admin" else own


def _job_where(access: Access, days: int):
    return (
        BackgroundJob.tenant_id == access.principal.tenant_id,
        operational_visibility(BackgroundJob, access),
        BackgroundJob.started_at >= datetime.now(UTC) - timedelta(days=days),
    )


async def database_ready(db: AsyncSession) -> None:
    """Verify the database connection used by dashboard read models."""
    await db.execute(text("SELECT 1"))


async def job_health(db: AsyncSession, access: Access) -> dict[str, int]:
    """Count only jobs in the caller's operational view."""
    stale = datetime.now(UTC) - timedelta(minutes=15)
    row = (await db.execute(select(
        func.count(),
        func.count().filter(BackgroundJob.status == "failed"),
        func.count().filter(BackgroundJob.status == "running", BackgroundJob.started_at < stale),
    ).where(*_job_where(access, 7)))).one()
    return {"total": row[0], "failed": row[1], "stale": row[2]}


async def jobs(
    db: AsyncSession,
    access: Access,
    *,
    days=7,
    status=None,
    kind=None,
    correlation_id: uuid.UUID | None = None,
    limit=100,
) -> list[BackgroundJob]:
    stmt = select(BackgroundJob).where(*_job_where(access, days))
    if status:
        stmt = stmt.where(BackgroundJob.status == status)
    if kind:
        stmt = stmt.where(BackgroundJob.kind == kind)
    if correlation_id:
        stmt = stmt.where(BackgroundJob.correlation_id == correlation_id)
    stmt = stmt.order_by(BackgroundJob.started_at.desc(), BackgroundJob.id.desc()).limit(limit)
    return list((await db.execute(stmt)).scalars())


async def visible_job_by_id(db: AsyncSession, access: Access, job_id: uuid.UUID, *, lock=False) -> BackgroundJob | None:
    stmt = select(BackgroundJob).where(
        BackgroundJob.id == job_id,
        BackgroundJob.tenant_id == access.principal.tenant_id,
        operational_visibility(BackgroundJob, access),
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def job_kind_stats(
    db: AsyncSession, access: Access, *, days=7, correlation_id: uuid.UUID | None = None
) -> list[tuple]:
    stmt = (
        select(
            BackgroundJob.kind,
            func.count().filter(BackgroundJob.status == "ok"),
            func.count().filter(BackgroundJob.status == "failed"),
            func.count().filter(BackgroundJob.status == "running"),
            func.avg(BackgroundJob.duration_ms),
            func.percentile_cont(0.95).within_group(BackgroundJob.duration_ms),
        )
        .where(*_job_where(access, days))
        .group_by(BackgroundJob.kind)
    )
    if correlation_id:
        stmt = stmt.where(BackgroundJob.correlation_id == correlation_id)
    return list((await db.execute(stmt)).all())


async def job_series(
    db: AsyncSession, access: Access, *, days: int = 7, status: str | None = None,
    kind: str | None = None, correlation_id: uuid.UUID | None = None,
) -> list[dict]:
    """Daily job counts after the same principal filter as the job list."""
    day = func.date(BackgroundJob.started_at)
    stmt = select(
        day,
        func.count().filter(BackgroundJob.status == "ok"),
        func.count().filter(BackgroundJob.status == "failed"),
        func.count().filter(BackgroundJob.status == "running"),
    ).where(*_job_where(access, days)).group_by(day).order_by(day)
    if status:
        stmt = stmt.where(BackgroundJob.status == status)
    if kind:
        stmt = stmt.where(BackgroundJob.kind == kind)
    if correlation_id:
        stmt = stmt.where(BackgroundJob.correlation_id == correlation_id)
    return [
        {"date": date.isoformat(), "ok": ok, "failed": failed, "running": running}
        for date, ok, failed, running in (await db.execute(stmt)).all()
    ]


def _sample_where(access: Access, days: int):
    return (
        SearchRunSample.tenant_id == access.principal.tenant_id,
        operational_visibility(SearchRunSample, access),
        SearchRunSample.created_at >= datetime.now(UTC) - timedelta(days=days),
    )


async def search_health(db: AsyncSession, access: Access, *, days=7) -> dict:
    """Exact SQL aggregates after visibility, including median stage times."""
    where = _sample_where(access, days)
    p50 = func.percentile_cont(0.5).within_group(SearchRunSample.total_ms)
    p95 = func.percentile_cont(0.95).within_group(SearchRunSample.total_ms)
    stats = (
        await db.execute(
            select(
                func.count(),
                p50,
                p95,
                func.avg(SearchRunSample.matched),
                func.avg(SearchRunSample.returned),
                func.avg(SearchRunSample.tokens),
                func.count().filter(SearchRunSample.returned == 0),
                func.count().filter(SearchRunSample.retrieval == "vector"),
            ).where(*where)
        )
    ).one()
    stage = func.jsonb_each_text(SearchRunSample.stages_ms).table_valued("key", "value").lateral()
    stage_rows = (
        await db.execute(
            select(
                stage.c.key,
                func.percentile_cont(0.5).within_group(cast(stage.c.value, Float)),
                func.percentile_cont(0.95).within_group(cast(stage.c.value, Float)),
            )
            .select_from(SearchRunSample)
            .join(stage, true())
            .where(*where)
            .group_by(stage.c.key)
        )
    ).all()
    cut = func.jsonb_each_text(SearchRunSample.cuts).table_valued("key", "value").lateral()
    cut_rows = (
        await db.execute(
            select(cut.c.key, func.sum(cast(cut.c.value, Float)))
            .select_from(SearchRunSample)
            .join(cut, true())
            .where(*where)
            .group_by(cut.c.key)
        )
    ).all()
    by_day = (
        await db.execute(
            select(func.date(SearchRunSample.created_at), func.count())
            .where(*where)
            .group_by(func.date(SearchRunSample.created_at))
            .order_by(func.date(SearchRunSample.created_at))
        )
    ).all()
    retrieval_rows = (
        await db.execute(
            select(SearchRunSample.retrieval, func.count()).where(*where).group_by(SearchRunSample.retrieval)
        )
    ).all()
    rerank_rows = (
        await db.execute(select(SearchRunSample.rerank, func.count()).where(*where).group_by(SearchRunSample.rerank))
    ).all()
    count = stats[0]
    matched_total = (
        await db.execute(select(func.coalesce(func.sum(SearchRunSample.matched), 0)).where(*where))
    ).scalar_one()
    return {
        "days": days,
        "scope": "service_and_own" if access.principal.role == "admin" else "own",
        "runs": count,
        "latency": {"p50": float(stats[1] or 0), "p95": float(stats[2] or 0)},
        "avg": {"matched": float(stats[3] or 0), "returned": float(stats[4] or 0), "tokens": float(stats[5] or 0)},
        "empty_share": float(stats[6] or 0) / count if count else 0,
        "vector_share": float(stats[7] or 0) / count if count else 0,
        "stages": [{"name": name, "p50": float(median)} for name, median, _ in stage_rows],
        "stages_p95": [{"name": name, "p95": float(p95_value)} for name, _, p95_value in stage_rows],
        "cut": {name: float(value) / matched_total if matched_total else 0 for name, value in cut_rows},
        "by_day": [{"date": date.isoformat(), "runs": total} for date, total in by_day],
        "sources": dict(retrieval_rows),
        "rerank": dict(rerank_rows),
    }
