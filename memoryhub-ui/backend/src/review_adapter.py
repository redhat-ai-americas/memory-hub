"""Review queue over HTTP.

Thin routes over ``memoryhub_core.services.review_queue`` (assignment and
decisions, one transaction each) and ``memoryhub_core.queries.review_queue``
(reads filtered by ``Access.review_request_clause``). Nothing here builds SQL
or decides who may review what.

- ``GET  /api/review``: requests the viewer may decide, with filters and
  counts, plus unresolved contradiction reports they may resolve.
- ``GET  /api/review/{id}``: one request with its memory and history.
  Opening it is recorded as ``request.read``.
- ``POST /api/review/{id}/assign``: take a request, or hand it back.
- ``POST /api/review/{id}/decision``: approve or reject.
- ``POST /api/memory/{id}/hard-delete-request``: a moderator asks for a
  memory to be removed for good; another moderator decides.

Contradiction reports appear in the queue with kind ``contradiction`` and are
still resolved through ``PATCH /api/contradictions/{id}`` (#738).
"""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from memoryhub_core.config import MinIOSettings
from memoryhub_core.exceptions import (
    DecisionUnavailableError,
    DuplicateRequestError,
    MemoryNotFoundError,
    RequestForbiddenError,
    RequestNotFoundError,
    RequestNotOpenError,
    RequestSelfDecisionError,
    RequestValidationError,
)
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.requests import REQUEST_KINDS, ReviewRequest
from memoryhub_core.queries import review_queue as queue_queries
from memoryhub_core.services import review_queue
from memoryhub_core.services.requests import MAX_REASON, create_hard_delete_request
from memoryhub_core.storage.s3 import S3StorageAdapter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import Access, AccessDep
from src.database import get_db
from src.human_adapters import OptionalEmbeddingDep

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]
Page = Annotated[int, Query(ge=1)]
PerPage = Annotated[int, Query(ge=1, le=queue_queries.MAX_PAGE)]
Kind = Literal["promotion", "shared_knowledge", "project_access", "restore", "hard_delete", "contradiction"]


@lru_cache(maxsize=1)
def get_review_s3_adapter() -> S3StorageAdapter | None:
    """Return the configured S3 adapter for promotion of S3-backed memories."""
    settings = MinIOSettings()
    return S3StorageAdapter(settings) if settings.access_key else None


ReviewS3Dep = Annotated[S3StorageAdapter | None, Depends(get_review_s3_adapter)]


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["approve", "reject"]
    comment: str = Field(min_length=1, max_length=MAX_REASON)


class AssignBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    take: bool = True


class HardDeleteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=MAX_REASON)


def _memory(access: Access, node: MemoryNode | None) -> dict | None:
    if node is None:
        return None
    hidden = access.hides_content(node)
    return {
        "id": str(node.id), "stub": None if hidden else node.stub, "content": None if hidden else node.content,
        "scope": node.scope, "scope_id": node.scope_id, "status": node.status, "version": node.version,
        "is_current": node.is_current, "deleted": node.deleted_at is not None, "redacted": hidden,
    }


def _item(
    access: Access,
    request: ReviewRequest,
    node: MemoryNode | None = None,
    *,
    opened: bool = False,
    allow_personal_promotion_preview: bool = False,
) -> dict:
    personal = request.memory_scope == "user" and access.principal.role == "admin"
    preview = (
        opened and node is not None and allow_personal_promotion_preview
        and access.can_preview_promotion_source(request, node)
    )
    memory = None if personal or not opened else _memory(access, node)
    if preview and node is not None:
        memory = {
            "id": str(node.id), "stub": node.stub, "content": node.content,
            "scope": node.scope, "scope_id": node.scope_id, "status": node.status,
            "version": node.version, "is_current": node.is_current,
            "deleted": node.deleted_at is not None, "redacted": False,
        }
    if request.kind == "project_access":
        title = f"Join project {request.project_id}"
    elif personal:
        title = "Personal memory promotion request"
    elif not opened and request.kind in ("promotion", "shared_knowledge"):
        title = f"Publish memory to {request.target_scope}"
    elif not opened:
        title = f"{request.kind.replace('_', ' ').capitalize()} request"
    else:
        title = (memory or {}).get("stub") or "Memory not available"
    return {
        "kind": request.kind, "id": str(request.id), "title": title, "state": request.state,
        "outcome": request.outcome, "requested_by": None if personal else request.requested_by,
        "requested_at": None if personal else request.created_at,
        "reason": request.reason if preview else (None if personal else request.reason),
        "memory_id": str(request.memory_id) if request.memory_id and not personal else None,
        "memory_scope": request.memory_scope, "memory_scope_id": None if personal else request.memory_scope_id,
        "target_scope": request.target_scope, "target_scope_id": request.target_scope_id,
        "project": request.project_id, "project_role": request.project_role,
        "assigned_to": request.assigned_to, "assigned_at": request.assigned_at,
        "decided_by": request.decided_by, "decided_at": request.decided_at,
        "decision_reason": None if personal else request.decision_reason, "can_decide": request.state == "open",
        "memory": memory,
    }


def _history(event: AuditLog) -> dict:
    metadata = dict(event.event_metadata or {})
    return {"event_type": event.event_type, "actor_id": event.actor_id, "timestamp": event.timestamp,
            "outcome": metadata.get("outcome"), "details": metadata}


def _contradiction(report) -> dict:
    node = report.__dict__["memory"]
    return {
        "kind": "contradiction", "id": str(report.id), "title": node.stub, "state": "open",
        "requested_by": None, "requested_at": report.created_at, "reason": report.observed_behavior,
        "memory_id": str(report.memory_id), "memory_scope": node.scope, "memory_scope_id": node.scope_id,
        "confidence": report.confidence, "decide_at": f"/api/contradictions/{report.id}",
    }


@router.get("/api/review")
async def review_queue_list(
    db: DbDep, access: AccessDep,
    kind: Annotated[list[Kind] | None, Query()] = None,
    state: Literal["open", "decided", "withdrawn", "all"] = "open",
    assigned: Literal["me", "unassigned", "others"] | None = None,
    project: Annotated[str | None, Query(max_length=255)] = None,
    memory_status: Literal["quarantined"] | None = None,
    page: Page = 1, per_page: PerPage = 50,
):
    request_kinds = [k for k in kind or [] if k in REQUEST_KINDS]
    want_requests = not kind or bool(request_kinds)
    total, rows = (0, [])
    if want_requests:
        total, rows = await queue_queries.queue(db, access, kinds=request_kinds or None, state=state,
                                                assigned=assigned, project=project, page=page, per_page=per_page,
                                                memory_status=memory_status)
    open_reports = await queue_queries.open_contradictions(db, access)
    contradictions = []
    if (not kind or "contradiction" in kind) and state == "open" and assigned is None and memory_status is None:
        contradictions = [r for r in open_reports if not project or r.__dict__["memory"].scope_id == project]
    counts = {**await queue_queries.open_counts(db, access), "contradiction": len(open_reports)}
    return {
        "items": [_item(access, r) for r in rows],
        "contradictions": [_contradiction(r) for r in contradictions],
        "total": total, "page": page, "per_page": per_page, "counts": counts,
        "assigned_to_me": await queue_queries.assigned_to_me_count(db, access),
        "quarantine_followups": await queue_queries.quarantine_followup_count(db, access),
        "viewer": access.principal.username,
    }


@router.get("/api/review/{request_id}")
async def review_item(request_id: uuid.UUID, db: DbDep, access: AccessDep):
    try:
        request, node, events = await review_queue.open_for_review(
            db, access, request_id, include_personal_promotion_preview=True,
        )
        await db.commit()
    except RequestNotFoundError:
        await db.rollback()
        raise HTTPException(status_code=404, detail="Request not found") from None
    except Exception:
        await db.rollback()
        raise
    return {
        **_item(
            access, request, node,
            opened=request.state == "open",
            allow_personal_promotion_preview=True,
        ),
        "history": [_history(e) for e in events],
    }


@router.post("/api/review/{request_id}/assign")
async def review_assign(request_id: uuid.UUID, body: AssignBody, db: DbDep, access: AccessDep):
    try:
        request = await review_queue.assign(db, access, request_id, take=body.take)
        await db.commit()
    except RequestNotFoundError:
        await db.rollback()
        raise HTTPException(status_code=404, detail="Request not found") from None
    except RequestNotOpenError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception:
        await db.rollback()
        raise
    await db.refresh(request)
    return _item(access, request)


@router.post("/api/review/{request_id}/decision")
async def review_decision(request_id: uuid.UUID, body: DecisionBody, db: DbDep, access: AccessDep,
                          embedding: OptionalEmbeddingDep, s3_adapter: ReviewS3Dep):
    try:
        request = await review_queue.decide(db, access, request_id, approve=body.decision == "approve",
                                            reason=body.comment, embedding_service=embedding,
                                            s3_adapter=s3_adapter)
        await db.commit()
    except RequestNotFoundError:
        await db.rollback()
        raise HTTPException(status_code=404, detail="Request not found") from None
    except (RequestNotOpenError, RequestSelfDecisionError, RequestValidationError) as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except DecisionUnavailableError as exc:
        await db.rollback()
        raise HTTPException(status_code=501, detail=str(exc)) from None
    except Exception:
        await db.rollback()
        raise
    await review_queue.run_post_commit_work(db)
    await db.refresh(request)
    return {"id": str(request.id), "state": request.state, "outcome": request.outcome}


@router.post("/api/memory/{memory_id}/hard-delete-request", status_code=201)
async def request_hard_delete(memory_id: uuid.UUID, body: HardDeleteBody, db: DbDep, access: AccessDep):
    try:
        request = await create_hard_delete_request(db, access, memory_id, reason=body.reason)
        await db.commit()
    except MemoryNotFoundError:
        await db.rollback()
        raise HTTPException(status_code=404, detail="Memory not found") from None
    except RequestForbiddenError as exc:
        await db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except DuplicateRequestError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail={
            "message": "This memory already has an open hard-delete request",
            "request_id": str(exc.existing_id) if exc.existing_id else None,
        }) from None
    except RequestValidationError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception:
        await db.rollback()
        raise
    return {"id": str(request.id), "kind": request.kind, "state": request.state}
