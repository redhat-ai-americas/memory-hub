"""Dashboard transport for Core retrieval checks and operational history."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from memoryhub_core.queries import retrieval_ops as operations_queries
from memoryhub_core.services import retrieval_ops, saved_browse
from memoryhub_core.services.search import MAX_RESULTS
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import AccessDep
from src.database import get_db
from src.search_adapter import (
    SearchBody,
    _options,
    get_search_embedding,
    get_search_reranker,
)

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]
EmbeddingDep = Annotated[Any, Depends(get_search_embedding)]
RerankerDep = Annotated[Any, Depends(get_search_reranker)]


class SavedQueryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    request: SearchBody
    expected: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    visibility: Literal["private", "project"] = "private"
    project: str | None = Field(default=None, max_length=255)


class SavedQueryPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    request: SearchBody | None = None
    expected: list[uuid.UUID] | None = Field(default=None, max_length=100)
    visibility: Literal["private", "project"] | None = None
    project: str | None = Field(default=None, max_length=255)


class SavedBrowseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    filters: saved_browse.BrowseFilters


class SavedBrowseRename(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)


def _problem(exc: Exception) -> HTTPException:
    if isinstance(exc, retrieval_ops.CheckNotFoundError):
        return HTTPException(status_code=404, detail="Check not found")
    if isinstance(exc, retrieval_ops.CheckAccessError):
        return HTTPException(status_code=403, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


async def _save(db: AsyncSession, access: AccessDep, body: SavedQueryBody, check_id=None):
    if body.request.offset + body.request.max_results > MAX_RESULTS:
        raise HTTPException(status_code=422, detail="Search result limit exceeded")
    try:
        row = await retrieval_ops.save_query(
            db,
            access,
            name=body.name,
            request=body.request.model_dump(mode="json", exclude={"explain"}),
            options=_options(body.request),
            expected=body.expected,
            visibility=body.visibility,
            project=body.project,
            check_id=check_id,
        )
    except (
        retrieval_ops.CheckNotFoundError,
        retrieval_ops.CheckAccessError,
        retrieval_ops.CheckValidationError,
    ) as exc:
        raise _problem(exc) from None
    return row


@router.get("/api/saved-queries")
async def saved_queries(db: DbDep, access: AccessDep):
    rows = await operations_queries.checks(db, access)
    return {
        "items": [retrieval_ops.query_view(row, access.principal.username) for row in rows],
        "checks": sum(bool(row.expected_ids) for row in rows),
    }


@router.post("/api/saved-queries", status_code=201)
async def create_saved_query(body: SavedQueryBody, db: DbDep, access: AccessDep):
    row = await _save(db, access, body)
    return {"id": str(row.id)}


@router.patch("/api/saved-queries/{check_id}")
async def update_saved_query(check_id: uuid.UUID, body: SavedQueryPatch, db: DbDep, access: AccessDep):
    existing = await operations_queries.check_by_id(db, access, check_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Check not found")
    values = {
        "name": existing.name,
        "request": existing.request,
        "expected": existing.expected_ids,
        "visibility": existing.visibility,
        "project": existing.project_id,
    }
    values.update(body.model_dump(mode="json", exclude_unset=True))
    await _save(db, access, SavedQueryBody.model_validate(values), check_id)
    return {"ok": True}


@router.delete("/api/saved-queries/{check_id}", status_code=204)
async def delete_saved_query(check_id: uuid.UUID, db: DbDep, access: AccessDep):
    try:
        await retrieval_ops.delete_query(db, access, check_id)
    except (retrieval_ops.CheckNotFoundError, retrieval_ops.CheckAccessError) as exc:
        raise _problem(exc) from None


@router.get("/api/browse/saved-queries")
async def saved_browse_queries(db: DbDep, access: AccessDep):
    return {"items": await saved_browse.list_queries(db, access)}


@router.post("/api/browse/saved-queries", status_code=201)
async def save_browse_query(body: SavedBrowseBody, db: DbDep, access: AccessDep):
    try:
        return await saved_browse.save_query(db, access, name=body.name, filters=body.filters)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.patch("/api/browse/saved-queries/{query_id}")
async def rename_browse_query(query_id: uuid.UUID, body: SavedBrowseRename, db: DbDep, access: AccessDep):
    try:
        return await saved_browse.rename_query(db, access, query_id, body.name)
    except saved_browse.BrowseQueryNotFoundError:
        raise HTTPException(status_code=404, detail="Saved query not found") from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.delete("/api/browse/saved-queries/{query_id}", status_code=204)
async def delete_browse_query(query_id: uuid.UUID, db: DbDep, access: AccessDep):
    try:
        await saved_browse.delete_query(db, access, query_id)
    except saved_browse.BrowseQueryNotFoundError:
        raise HTTPException(status_code=404, detail="Saved query not found") from None


async def _visible_checks(db: AsyncSession, access: AccessDep):
    rows = await operations_queries.checks(db, access)
    return rows, {str(row.id): row for row in rows}


@router.get("/api/checks")
async def checks(db: DbDep, access: AccessDep):
    rows, visible = await _visible_checks(db, access)
    runs = await operations_queries.own_runs(db, access)
    projected = [await retrieval_ops.run_view(db, access, run, visible) for run in runs]
    return {
        "checks": [
            retrieval_ops.query_view(row, access.principal.username, runs[0] if runs else None)
            for row in rows
            if row.expected_ids
        ],
        "queries": [retrieval_ops.query_view(row, access.principal.username) for row in rows if not row.expected_ids],
        "last": await retrieval_ops.run_view(db, access, runs[0], visible, details=True) if runs else None,
        "runs": projected,
    }


@router.get("/api/checks/runs/{run_id}")
async def check_run(run_id: uuid.UUID, db: DbDep, access: AccessDep):
    run = await operations_queries.own_run_by_id(db, access, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    _, visible = await _visible_checks(db, access)
    return await retrieval_ops.run_view(db, access, run, visible, details=True)


@router.post("/api/checks/run")
async def run_checks(
    db: DbDep,
    access: AccessDep,
    embedding: EmbeddingDep,
    reranker: RerankerDep,
    ids: list[uuid.UUID] | None = Query(None),
):
    try:
        run = await retrieval_ops.run_checks(db, access, check_ids=ids, embedding=embedding, reranker=reranker)
    except (
        retrieval_ops.CheckNotFoundError,
        retrieval_ops.CheckAccessError,
        retrieval_ops.CheckValidationError,
    ) as exc:
        raise _problem(exc) from None
    _, visible = await _visible_checks(db, access)
    return await retrieval_ops.run_view(db, access, run, visible, details=True)


@router.get("/api/operations")
async def operations(
    db: DbDep,
    access: AccessDep,
    days: Literal[1, 7, 30] = 7,
    status: Literal["running", "ok", "failed"] | None = None,
    kind: str | None = Query(default=None, max_length=64),
    correlation_id: uuid.UUID | None = None,
):
    rows = await operations_queries.jobs(db, access, days=days, status=status, kind=kind, correlation_id=correlation_id)
    stats = await operations_queries.job_kind_stats(db, access, days=days, correlation_id=correlation_id)
    series = await operations_queries.job_series(
        db, access, days=days, status=status, kind=kind, correlation_id=correlation_id,
    )
    kinds: dict[str, dict] = {}
    for job_kind, ok, failed, running, avg_ms, p95_ms in stats:
        item = kinds.setdefault(
            job_kind,
            {
                "kind": job_kind,
                "label": job_kind.replace("_", " ").title(),
                "ok": 0,
                "failed": 0,
                "running": 0,
                "avg_ms": 0,
                "p95_ms": 0,
            },
        )
        item.update(ok=ok, failed=failed, running=running)
        if avg_ms is not None:
            item["avg_ms"] = float(avg_ms)
            item["p95_ms"] = float(p95_ms or 0)
    return {
        "items": [retrieval_ops.job_view(row) for row in rows],
        "kinds": list(kinds.values()),
        "by_day": series,
        "days": days,
        "scope": "service_and_own" if access.principal.role == "admin" else "own",
    }


@router.post("/api/operations/{job_id}/retry")
async def retry_job(job_id: uuid.UUID, db: DbDep, access: AccessDep, embedding: EmbeddingDep, reranker: RerankerDep):
    job = await operations_queries.visible_job_by_id(db, access, job_id, lock=True)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.owner_id != access.principal.username:
        raise HTTPException(status_code=403, detail="Only the owner can retry this job")
    if job.status != "failed" or not job.retryable or job.kind != "retrieval_checks":
        raise HTTPException(status_code=409, detail="Job cannot be retried")
    try:
        await retrieval_ops.run_checks(
            db,
            access,
            check_ids=[uuid.UUID(value) for value in job.detail["check_ids"]],
            embedding=embedding,
            reranker=reranker,
            trigger="retry",
            retry_of=job.id,
            correlation_id=job.correlation_id,
            attempts=job.attempts + 1,
        )
    except (
        retrieval_ops.CheckNotFoundError,
        retrieval_ops.CheckAccessError,
        retrieval_ops.CheckValidationError,
    ) as exc:
        raise _problem(exc) from None
    return {"ok": True}
