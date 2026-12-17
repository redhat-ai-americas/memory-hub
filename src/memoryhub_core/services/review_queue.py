"""Review queue decisions: assignment, opening a request, and deciding it.

A decision is one transaction, in this order::

    lock the request row
      -> authorize the reviewer (Access.can_decide_request)
      -> apply the change through the service that owns it (approve only)
      -> mark the request decided (services.requests.mark_decided)
      -> stage the request.decided audit event
    and the caller commits once.

If any step fails, including the audit write, nothing is kept. The change is
delegated, never re-implemented here:

- promotion and shared knowledge: ``services.promotion.promote_memory``;
- project access: ``services.project_governance.add_member``, with the
  reviewer as actor, so the reviewer's live project role is rechecked and
  ``project.member_added`` is audited as for any other membership change;
- restore from quarantine: ``services.admin.restore_memory``;
- restore from deletion and hard delete: the lifecycle service.

The lifecycle contract is ``LifecycleService``: two coroutines that change
the memory in the caller's transaction, check the reviewer's moderation
authority and never commit. ``memoryhub_core.services.lifecycle`` provides
them; a deployment without that module answers ``DecisionUnavailableError``
for those two decisions. A memory that can no longer be restored or removed
turns into ``RequestValidationError``, so the reviewer rejects the request.

Contradiction reports are listed with the queue but decided on their own
path (``services.memory.review_contradiction``, #738). Notifications about a
decision are built later from the ``request.decided`` event; nothing
here writes a notification.
"""

from __future__ import annotations

import importlib
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.actor import ActorContext
from memoryhub_core.authorization.human import Access
from memoryhub_core.config import AppSettings
from memoryhub_core.exceptions import (
    DecisionUnavailableError,
    LifecycleConflictError,
    MemoryAccessDeniedError,
    MemoryNotFoundError,
    ProjectAccessDeniedError,
    ProjectNotFoundError,
    ProjectReadOnlyError,
    RequestNotFoundError,
    RequestNotOpenError,
    RequestValidationError,
)
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.requests import ReviewRequest
from memoryhub_core.queries import memories as memory_queries
from memoryhub_core.queries import projects as project_queries
from memoryhub_core.queries import promotion_ownership
from memoryhub_core.queries import requests as request_queries
from memoryhub_core.queries import review_queue as queue_queries
from memoryhub_core.services import admin as moderation
from memoryhub_core.services import project_governance
from memoryhub_core.services.audit import stage_event
from memoryhub_core.services.embeddings import EmbeddingService
from memoryhub_core.services.extraction_runner import trigger_extraction
from memoryhub_core.services.project import get_projects_for_user
from memoryhub_core.services.promotion import promote_memory
from memoryhub_core.services.requests import mark_decided, require_decision_reason

_POST_COMMIT_EXTRACTIONS = "memoryhub_review_queue_post_commit_extractions"


async def run_post_commit_work(session: AsyncSession) -> None:
    """Schedule side work that must wait until the caller commits a decision."""
    extractions = session.info.pop(_POST_COMMIT_EXTRACTIONS, [])
    for extraction in extractions:
        await trigger_extraction(**extraction)


class LifecycleService(Protocol):
    """What the review queue needs from the lifecycle service."""

    async def restore_deleted(self, session: AsyncSession, *, memory_id: uuid.UUID, tenant_id: str,
                              actor_id: str, access: Access | None = None) -> dict: ...

    async def hard_delete(self, session: AsyncSession, *, memory_id: uuid.UUID, tenant_id: str, actor_id: str,
                          reason: str, access: Access | None = None) -> dict: ...


def default_lifecycle() -> LifecycleService | None:
    """The lifecycle module, once it exists."""
    try:
        return importlib.import_module("memoryhub_core.services.lifecycle")  # type: ignore[return-value]
    except ModuleNotFoundError:
        return None


async def _locked_for(session: AsyncSession, access: Access, request_id: uuid.UUID) -> ReviewRequest:
    request = await request_queries.request_row(session, request_id, access.principal.tenant_id, lock=True)
    if request is None:
        # A request the caller may not review is not shown to exist.
        raise RequestNotFoundError(request_id)
    _require_reviewer(access, request)
    if request.state != "open":
        raise RequestNotOpenError(request_id, request.state)
    return request


def _require_reviewer(access: Access, request: ReviewRequest) -> None:
    if not access.can_decide_request(request):
        raise RequestNotFoundError(request.id)


async def assign(session: AsyncSession, access: Access, request_id: uuid.UUID, *, take: bool) -> ReviewRequest:
    """Take an open request (``take``) or hand it back to the queue.

    A reviewer takes requests for themselves. Any reviewer of the request may
    hand it back, so a request is never stuck with someone who left.
    """
    request = await _locked_for(session, access, request_id)
    previous = request.assigned_to
    if take:
        request.assigned_to = access.principal.username
        request.assigned_at = datetime.now(UTC)
    else:
        request.assigned_to = None
        request.assigned_at = None
    await session.flush()
    _audit(session, request, "request.assigned" if take else "request.unassigned", access,
           assigned_to=request.assigned_to, previous=previous)
    return request


async def open_for_review(session: AsyncSession, access: Access, request_id: uuid.UUID):
    """A reviewer opens a request: returns it, its memory and its history.

    Opening is recorded as ``request.read``; the requester sees it in their
    activity feed. The caller commits.
    """
    request = await queue_queries.reviewable_request(session, access, request_id)
    if request is None:
        raise RequestNotFoundError(request_id)
    nodes = {}
    if request.state == "open":
        nodes = await queue_queries.request_memories(session, access, [request])
        _audit(session, request, "request.read", access)
        await session.flush()
    history = [] if request.memory_scope == "user" else await queue_queries.history(session, request)
    return request, nodes.get(request.memory_id), history


async def decide(
    session: AsyncSession,
    access: Access,
    request_id: uuid.UUID,
    *,
    approve: bool,
    reason: str,
    embedding_service: EmbeddingService | None = None,
    lifecycle: LifecycleService | None = None,
    s3_refs_to_delete: list[str] | None = None,
) -> ReviewRequest:
    """Decide an open request in the caller's transaction (see the module docstring).

    Raises ``RequestNotFoundError`` for a request the caller may not review,
    ``RequestNotOpenError`` when it was decided or withdrawn meanwhile,
    ``RequestValidationError`` when the change can no longer be applied (the
    reviewer then rejects it), and ``DecisionUnavailableError`` when the
    owning service does not exist yet.
    """
    reason = require_decision_reason(reason)
    request = await _locked_for(session, access, request_id)
    details = {}
    if approve:
        details = await _apply(session, access, request, embedding_service=embedding_service,
                               lifecycle=lifecycle if lifecycle is not None else default_lifecycle())
        if s3_refs_to_delete is not None:
            s3_refs_to_delete.extend(details.pop("s3_refs_to_delete", []))
    post_commit_extraction = details.pop("_post_commit_extraction", None)
    decided = await mark_decided(
        session, request.id, tenant_id=request.tenant_id, decided_by=access.principal.username,
        outcome="approved" if approve else "rejected", reason=reason, details=details,
        authorize=lambda locked: _require_reviewer(access, locked),
    )
    if post_commit_extraction is not None:
        session.info.setdefault(_POST_COMMIT_EXTRACTIONS, []).append(post_commit_extraction)
    return decided


async def _apply(session, access: Access, request: ReviewRequest, *, embedding_service, lifecycle) -> dict:
    tenant = request.tenant_id
    reviewer = access.principal.username
    if request.kind in ("promotion", "shared_knowledge"):
        node = await _memory(session, request, live=True)
        if node.status != "active" or not node.is_current:
            raise RequestValidationError("The memory changed since the request was made; reject it and ask again")
        owner = None
        if node.scope == "user":
            if not await promotion_ownership.requester_owns(session, node, request.requested_by):
                raise RequestValidationError("The requester no longer owns this personal memory")
            owner = request.requested_by
        if request.target_scope == "project" and request.target_scope_id not in await get_projects_for_user(
                session, request.requested_by):
            raise RequestValidationError("The requester is no longer a member of the target project")
        if request.target_scope == "project":
            try:
                await project_governance.require_manager(
                    session, ActorContext.for_reviewer(access), request.target_scope_id,
                )
            except (ProjectAccessDeniedError, ProjectNotFoundError, ProjectReadOnlyError) as exc:
                raise RequestValidationError(
                    f"You can no longer publish to project {request.target_scope_id}"
                ) from exc
        if embedding_service is None:
            raise DecisionUnavailableError("Publishing a memory needs the embedding service")
        promoted = await promote_memory(
            node.id, request.target_scope, session, embedding_service, tenant_id=tenant,
            promoted_by=request.requested_by, owner_id=owner,
            target_scope_id=request.target_scope_id, commit=False,
        )
        details = {"published_memory_id": str(promoted.id)}
        if AppSettings().entity_extraction_enabled and promoted.scope != "entity":
            details["_post_commit_extraction"] = {
                "memory_id": promoted.id,
                "content": promoted.content,
                "tenant_id": tenant,
                "owner_id": promoted.owner_id,
                "embedding_service": embedding_service,
            }
        return details
    if request.kind == "project_access":
        if await project_queries.project_by_name(session, request.project_id, tenant) is None:
            raise RequestValidationError(f"Project {request.project_id} no longer exists")
        role = request.project_role or "member"
        try:
            added = await project_governance.add_member(
                session, ActorContext.for_reviewer(access), request.project_id, request.requested_by, role,
            )
        except ProjectReadOnlyError:
            raise RequestValidationError(f"Project {request.project_id} is archived") from None
        except ProjectAccessDeniedError:
            raise RequestValidationError(
                f"You can no longer grant the {role} role in project {request.project_id}"
            ) from None
        return {"membership_added": added}
    if request.kind == "restore":
        node = await _memory(session, request)
        if node.deleted_at is not None:
            async with _lifecycle_errors():
                restored = await _lifecycle(lifecycle).restore_deleted(
                    session, memory_id=node.id, tenant_id=tenant, actor_id=reviewer, access=access)
            return {"restored_from": "deleted", "restored": (restored or {}).get("restored")}
        if node.status != "quarantined":
            raise RequestValidationError("The memory is no longer quarantined")
        await moderation.restore_memory(session, memory_id=node.id, tenant_id=tenant, actor_id=reviewer,
                                        reason=request.reason or "Restore request approved", commit=False,
                                        actor_type="user")
        return {"restored_from": "quarantined"}
    if request.kind == "hard_delete":
        node = await _memory(session, request)
        async with _lifecycle_errors():
            removed = await _lifecycle(lifecycle).hard_delete(
                session, memory_id=node.id, tenant_id=tenant, actor_id=reviewer, reason=request.reason or "",
                access=access)
        return {
            "hard_deleted": True,
            "removed": (removed or {}).get("removed"),
            "s3_refs_to_delete": (removed or {}).get("s3_refs", []),
        }
    raise RequestValidationError(f"Requests of kind '{request.kind}' cannot be decided here")


async def _memory(session, request: ReviewRequest, *, live: bool = False) -> MemoryNode:
    node = None
    if request.memory_id is not None:
        node = await memory_queries.get_memory_row(session, request.memory_id, request.tenant_id, live=live)
    if node is None:
        raise RequestValidationError("The memory no longer exists; reject the request")
    return node


@asynccontextmanager
async def _lifecycle_errors():
    """A memory that changed since the request is a reason to reject it, not a server error."""
    try:
        yield
    except (LifecycleConflictError, MemoryAccessDeniedError, MemoryNotFoundError) as exc:
        raise RequestValidationError(str(exc)) from exc


def _lifecycle(lifecycle: LifecycleService | None) -> LifecycleService:
    if lifecycle is None:
        raise DecisionUnavailableError("Restoring deleted memories and hard delete arrive with the lifecycle service")
    return lifecycle


def _audit(session, request: ReviewRequest, event_type: str, access: Access, **extra) -> None:
    metadata = {"request_id": str(request.id), "kind": request.kind,
                **{key: value for key, value in extra.items() if value is not None}}
    stage_event(session, actor_id=access.principal.username, tenant_id=request.tenant_id, event_type=event_type,
                scope=request.memory_scope or ("project" if request.kind == "project_access" else "request"),
                owner_id=request.requested_by, memory_id=request.memory_id, metadata=metadata)
