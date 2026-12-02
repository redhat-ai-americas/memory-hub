"""My requests over HTTP: submit, list, read and withdraw (C2).

Thin routes over ``memoryhub_core.services.requests`` (validation, state
changes, audit) and ``memoryhub_core.queries.requests`` (reads). Nothing
here builds SQL or changes a row. Deciding a request belongs to the review
queue; a person only follows their own requests here.

- ``GET  /api/me/requests``: the viewer's requests and counts by state.
- ``POST /api/me/requests``: submit a request.
- ``GET  /api/me/requests/{id}``: one of the viewer's requests.
- ``POST /api/me/requests/{id}/withdraw``: take back an open request.

Requests are submitted by users. An Admin owns no memories, so these routes
answer 403 for Admins rather than an empty list.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from memoryhub_core.exceptions import (
    DuplicateRequestError,
    MemoryNotFoundError,
    ProjectNotFoundError,
    RequestForbiddenError,
    RequestNotFoundError,
    RequestNotOpenError,
    RequestValidationError,
)
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.requests import ReviewRequest
from memoryhub_core.queries import personal_sharing as sharing_queries
from memoryhub_core.queries import requests as request_queries
from memoryhub_core.services import personal_sharing
from memoryhub_core.services.personal_sharing import (
    SharingForbiddenError,
    SharingNotFoundError,
    SharingValidationError,
)
from memoryhub_core.services.requests import MAX_REASON, create_request, withdraw_request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import Access, AccessDep
from src.database import get_db

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]

SCOPE_LABELS = {
    "user": "Personal", "project": "Project", "organizational": "Organizational", "enterprise": "Enterprise",
    "campaign": "Campaign", "role": "Role", "quarantined": "Quarantined", "deleted": "Deleted",
}


class NewRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["promotion", "shared_knowledge", "project_access", "restore"]
    memory_id: uuid.UUID | None = None
    target_scope: str | None = Field(default=None, max_length=50)
    project: str | None = Field(default=None, min_length=1, max_length=255)
    project_role: str | None = Field(default=None, max_length=50)
    reason: str | None = Field(default=None, max_length=MAX_REASON)


class SharingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class InvitationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memory_id: uuid.UUID
    recipient: str = Field(min_length=1, max_length=255)


def _users_only(access: Access) -> None:
    if access.principal.role != "user":
        raise HTTPException(status_code=403, detail="Requests are submitted by users")


def _sharing_error(exc: Exception) -> HTTPException:
    if isinstance(exc, SharingNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, SharingForbiddenError):
        return HTTPException(status_code=403, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


@router.get("/api/me/promotion-sharing")
async def promotion_sharing(db: DbDep, access: AccessDep):
    _users_only(access)
    rows = await sharing_queries.owner_invitations(db, access)
    return {
        "enabled": await personal_sharing.sharing_enabled(db, access),
        "invitations": [{
            "id": str(invite.id), "memory_id": str(node.id), "memory_stub": node.stub,
            "recipient": invite.recipient_id, "created_at": invite.created_at,
        } for invite, node in rows],
    }


@router.patch("/api/me/promotion-sharing")
async def update_promotion_sharing(body: SharingBody, db: DbDep, access: AccessDep):
    _users_only(access)
    try:
        enabled = await personal_sharing.set_sharing_enabled(db, access, body.enabled)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return {"enabled": enabled}


@router.get("/api/me/promotion-invitations/received")
async def received_promotion_invitations(db: DbDep, access: AccessDep):
    _users_only(access)
    rows = await sharing_queries.received_invitations(db, access)
    return {"items": [{
        "id": str(invite.id), "memory_id": str(node.id), "stub": node.stub,
        "content": node.content, "owner": invite.owner_id, "created_at": invite.created_at,
    } for invite, node in rows]}


@router.post("/api/me/promotion-invitations", status_code=201)
async def create_promotion_invitation(body: InvitationBody, db: DbDep, access: AccessDep):
    _users_only(access)
    try:
        invite = await personal_sharing.invite_to_propose(db, access, body.memory_id, body.recipient)
        await db.commit()
    except (SharingForbiddenError, SharingNotFoundError, SharingValidationError) as exc:
        await db.rollback()
        raise _sharing_error(exc) from None
    except Exception:
        await db.rollback()
        raise
    return {"id": str(invite.id), "memory_id": str(invite.memory_id), "recipient": invite.recipient_id,
            "created_at": invite.created_at}


@router.delete("/api/me/promotion-invitations/{invitation_id}")
async def revoke_promotion_invitation(invitation_id: uuid.UUID, db: DbDep, access: AccessDep):
    _users_only(access)
    try:
        await personal_sharing.revoke_invitation(db, access, invitation_id)
        await db.commit()
    except (SharingForbiddenError, SharingNotFoundError) as exc:
        await db.rollback()
        raise _sharing_error(exc) from None
    except Exception:
        await db.rollback()
        raise
    return {"revoked": True}


def _label(scope: str | None, scope_id: str | None = None) -> str | None:
    if scope == "project" and scope_id:
        return scope_id
    return SCOPE_LABELS.get(scope, scope) if scope else None


def _view(request: ReviewRequest, node: MemoryNode | None) -> dict:
    """The design's MyRequest shape. ``node`` is set only when the requester may see it."""
    if request.kind == "project_access":
        title = f"Join project {request.project_id}"
    else:
        title = node.stub if node is not None else "Memory not available"
    if request.kind == "restore":
        state_now = None if node is None else "deleted" if node.deleted_at is not None else (
            "quarantined" if node.status == "quarantined" else None)
        from_scope, from_label = state_now, _label(state_now)
        to_scope, to_label = request.memory_scope, _label(request.memory_scope, request.memory_scope_id)
    else:
        from_scope, from_label = request.memory_scope, _label(request.memory_scope, request.memory_scope_id)
        to_scope, to_label = request.target_scope, _label(request.target_scope, request.target_scope_id)
    is_open = request.state == "open"
    return {
        "id": str(request.id), "kind": request.kind, "title": title,
        "memory_id": str(request.memory_id) if request.memory_id else None,
        "from_scope": from_scope, "from_label": from_label, "to_scope": to_scope, "to_label": to_label,
        "project": request.project_id, "project_role": request.project_role,
        "submitted_at": request.created_at, "submitted_via": request.requested_via,
        "state": request.state,
        "waiting_for": ("project_owner" if request.kind == "project_access" else "review") if is_open else None,
        "queue_position": None, "sla": None, "note": request.reason,
        "outcome": request.outcome, "decided_by": request.decided_by, "decided_by_role": None,
        "decided_at": request.decided_at, "reason": request.decision_reason,
        "withdrawn_at": request.withdrawn_at,
    }


async def _one(db: AsyncSession, access: Access, request: ReviewRequest) -> dict:
    nodes = await request_queries.request_memories(db, access, [request])
    return _view(request, nodes.get(request.memory_id))


@router.get("/api/me/requests")
async def my_requests(db: DbDep, access: AccessDep,
                      state: Annotated[Literal["open", "decided", "withdrawn"] | None, Query()] = None):
    _users_only(access)
    rows = await request_queries.my_requests(db, access, state=state)
    nodes = await request_queries.request_memories(db, access, rows)
    return {"items": [_view(r, nodes.get(r.memory_id)) for r in rows],
            "counts": await request_queries.my_state_counts(db, access)}


@router.post("/api/me/requests", status_code=201)
async def submit_request(body: NewRequestBody, db: DbDep, access: AccessDep):
    _users_only(access)
    try:
        request = await create_request(
            db, access, kind=body.kind, memory_id=body.memory_id, target_scope=body.target_scope,
            project=body.project, project_role=body.project_role, reason=body.reason,
        )
        await db.commit()
    except (MemoryNotFoundError, ProjectNotFoundError) as exc:
        await db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except RequestForbiddenError as exc:
        await db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except DuplicateRequestError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail={
            "message": "An identical request is already open",
            "request_id": str(exc.existing_id) if exc.existing_id else None,
        }) from None
    except RequestValidationError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception:
        await db.rollback()
        raise
    await db.refresh(request)
    return await _one(db, access, request)


@router.get("/api/me/requests/{request_id}")
async def my_request(request_id: uuid.UUID, db: DbDep, access: AccessDep):
    _users_only(access)
    request = await request_queries.my_request(db, access, request_id)
    if request is None:
        raise HTTPException(status_code=404, detail="Request not found")
    return await _one(db, access, request)


@router.post("/api/me/requests/{request_id}/withdraw")
async def withdraw(request_id: uuid.UUID, db: DbDep, access: AccessDep):
    _users_only(access)
    try:
        request = await withdraw_request(db, access, request_id)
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
    return await _one(db, access, request)
