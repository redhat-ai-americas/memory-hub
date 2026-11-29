"""Request lifecycle: submit, withdraw, and the decided transition.

One write path for manual requests from the dashboard. Automated curation,
Dreaming, and MCP promotion do not submit review requests. Each change is
validated here (the transport only maps errors), takes the request row lock
when it changes state, and stages its audit event in the caller's transaction:
if the audit row cannot be written, the change rolls back with it. The caller
commits.

``mark_decided`` only moves the request to its final state. The change the
request asks for (promotion, membership, moderation, restore) is applied by
the service that owns it, in the same transaction, by the review queue.

Every request must have a reviewer (``Access.can_decide_request``). An Admin
never reviews anything about a personal memory (#667), so a personal memory
is published to a project (reviewed by that project's admins) rather than
straight to organizational scope, and only shared memories can be asked
back from quarantine or deletion.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.exceptions import (
    DuplicateRequestError,
    MemoryNotFoundError,
    ProjectNotFoundError,
    RequestForbiddenError,
    RequestNotFoundError,
    RequestNotOpenError,
    RequestSelfDecisionError,
    RequestValidationError,
)
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.project import PROJECT_ROLES as MEMBERSHIP_ROLES
from memoryhub_core.models.requests import REQUEST_OUTCOMES, ReviewRequest
from memoryhub_core.queries import memories as memory_queries
from memoryhub_core.queries import projects as project_queries
from memoryhub_core.queries import requests as request_queries
from memoryhub_core.services.audit import stage_event
from memoryhub_core.services.promotion import PROMOTION_ORDER

# Kinds a person submits. Hard-delete requests are raised by moderators
# (``create_hard_delete_request``).
USER_KINDS = ("promotion", "shared_knowledge", "project_access", "restore")
# Scopes a memory can be promoted or submitted to, by the existing promotion
# service. Campaigns are not a promotion target yet.
PROMOTION_TARGETS = ("project", "organizational")
# Membership roles a person can ask for: every project role except owner,
# which only an owner grants, through a role change.
PROJECT_ROLES = tuple(role for role in MEMBERSHIP_ROLES if role != "owner")
MAX_REASON = 2000


def require_decision_reason(reason: str | None) -> str:
    """Normalize a decision reason before any requested change is applied."""
    if reason is None or not reason.strip():
        raise RequestValidationError("Give a reason for this decision")
    reason = reason.strip()
    if len(reason) > MAX_REASON:
        raise RequestValidationError(f"The reason is limited to {MAX_REASON} characters")
    return reason


async def create_request(
    session: AsyncSession,
    access: Access,
    *,
    kind: str,
    memory_id: uuid.UUID | None = None,
    target_scope: str | None = None,
    project: str | None = None,
    project_role: str | None = None,
    reason: str | None = None,
    via: str = "dashboard",
) -> ReviewRequest:
    """Submit a request as the person in ``access``.

    ``project`` names the project to join (``project_access``) or the target
    project of a promotion to project scope. Raises ``RequestForbiddenError``
    for admins (they own no memories and ask for nothing on a user's
    behalf), ``MemoryNotFoundError`` / ``ProjectNotFoundError`` for things
    the person may not see, ``RequestValidationError`` for an invalid ask and
    ``DuplicateRequestError`` when the same ask is already open. One person
    may have only one open access request per project, regardless of the
    requested role; they can withdraw it before asking for another role.
    """
    if access.principal.role != "user":
        raise RequestForbiddenError("Requests are submitted by users")
    if kind not in USER_KINDS:
        raise RequestValidationError(f"Unknown request kind '{kind}'")
    if reason is not None and len(reason) > MAX_REASON:
        raise RequestValidationError(f"The reason is limited to {MAX_REASON} characters")

    if kind in ("promotion", "shared_knowledge"):
        node = await _promotable_memory(session, access, memory_id, target_scope, project)
        target_scope_id = project if target_scope == "project" else None
        values = dict(memory=node, target_scope=target_scope, target_scope_id=target_scope_id,
                      dedupe_key=f"{node.id}:{target_scope}:{target_scope_id or ''}")
    elif kind == "project_access":
        if memory_id is not None or target_scope is not None:
            raise RequestValidationError("A project access request names a project and a role only")
        await _joinable_project(session, access, project, project_role)
        values = dict(memory=None, project_id=project, project_role=project_role, dedupe_key=f"project:{project}")
    else:
        node = await _restorable_memory(session, access, memory_id)
        values = dict(memory=node, dedupe_key=str(node.id))

    node = values.pop("memory")
    return await _insert(session, access, kind, node, values, reason=reason, via=via)


async def create_hard_delete_request(
    session: AsyncSession, access: Access, memory_id: uuid.UUID, *, reason: str, via: str = "dashboard",
) -> ReviewRequest:
    """A moderator asks for a memory to be removed for good; a second moderator decides.

    The memory may be live, quarantined or already soft-deleted. The
    moderator needs the same authority over its scope that deciding needs
    (``Access.can_decide_request``), so the two-person rule is between two
    moderators of that scope.
    """
    if access.principal.role != "admin":
        raise RequestForbiddenError("Hard-delete requests are raised by moderators")
    if not reason or not reason.strip():
        raise RequestValidationError("Give the reason for removing this memory for good")
    if len(reason) > MAX_REASON:
        raise RequestValidationError(f"The reason is limited to {MAX_REASON} characters")
    node = await memory_queries.get_memory_row(session, memory_id, access.principal.tenant_id)
    if node is None or node.scope == "user" or not access.can_read(node):
        raise MemoryNotFoundError(memory_id)
    if not access.moderates_scope(node.scope, node.scope_id, node.owner_id):
        raise RequestForbiddenError("You do not moderate this memory's scope")
    return await _insert(session, access, "hard_delete", node, {"dedupe_key": str(node.id)}, reason=reason,
                         via=via)


async def _insert(session, access: Access, kind: str, node: MemoryNode | None, values: dict, *, reason, via):
    tenant = access.principal.tenant_id
    existing = await request_queries.open_duplicate(session, tenant, access.principal.username, kind,
                                                    values["dedupe_key"])
    if existing is not None:
        raise DuplicateRequestError(existing)
    request = ReviewRequest(
        id=uuid.uuid4(), tenant_id=tenant, kind=kind, state="open", requested_by=access.principal.username,
        requested_via=via, reason=reason or None,
        memory_id=node.id if node is not None else None,
        memory_scope=node.scope if node is not None else None,
        memory_scope_id=node.scope_id if node is not None else None,
        memory_owner_id=node.owner_id if node is not None else None,
        **values,
    )
    try:
        # A second identical submit racing this one hits the open-request index.
        async with session.begin_nested():
            session.add(request)
            await session.flush()
    except IntegrityError as exc:
        if not _is_open_request_duplicate(exc):
            raise
        existing_id = await request_queries.open_duplicate(
            session, tenant, access.principal.username, kind, values["dedupe_key"]
        )
        if existing_id is None:
            raise
        raise DuplicateRequestError(existing_id) from None
    _audit(session, request, "request.created", access.principal.username)
    return request


async def withdraw_request(session: AsyncSession, access: Access, request_id: uuid.UUID) -> ReviewRequest:
    """The requester takes back an open request. Another person's request is not found."""
    request = await request_queries.request_row(session, request_id, access.principal.tenant_id, lock=True)
    if request is None or request.requested_by != access.principal.username:
        raise RequestNotFoundError(request_id)
    if request.state != "open":
        raise RequestNotOpenError(request_id, request.state)
    request.state = "withdrawn"
    request.withdrawn_at = datetime.now(UTC)
    await session.flush()
    _audit(session, request, "request.withdrawn", access.principal.username)
    return request


async def mark_decided(
    session: AsyncSession,
    request_id: uuid.UUID,
    *,
    tenant_id: str,
    decided_by: str,
    outcome: str,
    reason: str,
    authorize: Callable[[ReviewRequest], None],
    details: dict | None = None,
) -> ReviewRequest:
    """Move an open request to ``decided`` under its row lock.

    ``authorize`` is the required reviewer's permission check, run on the
    locked row before any state check. Whoever calls this applies the requested
    change in the same transaction and commits both together. Raises
    ``RequestNotOpenError`` when the request was decided or withdrawn
    meanwhile, and ``RequestSelfDecisionError`` for the requester. Every
    decision stores a non-empty reason.
    ``details`` (for example, the id of the published memory) go into the
    ``request.decided`` audit event.
    """
    reason = require_decision_reason(reason)
    if outcome not in REQUEST_OUTCOMES:
        raise RequestValidationError(f"Unknown outcome '{outcome}'")
    request = await request_queries.request_row(session, request_id, tenant_id, lock=True)
    if request is None:
        raise RequestNotFoundError(request_id)
    authorize(request)
    if request.state != "open":
        raise RequestNotOpenError(request_id, request.state)
    if request.requested_by == decided_by:
        raise RequestSelfDecisionError(request_id)
    request.state = "decided"
    request.outcome = outcome
    request.decided_by = decided_by
    request.decided_at = datetime.now(UTC)
    request.decision_reason = reason
    await session.flush()
    _audit(session, request, "request.decided", decided_by, outcome=outcome, **(details or {}))
    return request


async def _promotable_memory(session, access: Access, memory_id, target_scope, project) -> MemoryNode:
    if memory_id is None:
        raise RequestValidationError("Choose the memory to promote")
    tenant = access.principal.tenant_id
    node = await memory_queries.get_memory_row(session, memory_id, tenant, live=True)
    if node is None or not access.can_read(node):
        raise MemoryNotFoundError(memory_id)
    # Only the current, active version can be promoted; quarantined or
    # superseded versions are not offered for review.
    if node.status != "active" or not node.is_current:
        raise MemoryNotFoundError(memory_id)
    if not access.can_write(node):
        raise RequestForbiddenError("You can only promote a current memory you may change")
    if target_scope not in PROMOTION_TARGETS:
        raise RequestValidationError(f"The target scope must be one of: {', '.join(PROMOTION_TARGETS)}")
    if node.scope not in PROMOTION_ORDER or PROMOTION_ORDER.index(node.scope) >= PROMOTION_ORDER.index(target_scope):
        raise RequestValidationError(f"A {node.scope} memory cannot move to {target_scope} scope")
    if node.scope == "user" and target_scope != "project":
        # A separate request promotes the resulting shared copy to organizational scope.
        raise RequestValidationError("Share a personal memory with a project first; the project can publish it further")
    if target_scope == "project":
        if not project:
            raise RequestValidationError("Choose the project to promote to")
        if await project_queries.project_by_name(session, project, tenant) is None:
            raise ProjectNotFoundError(project)
        if not await project_queries.human_membership(session, access, project):
            raise RequestForbiddenError("You can only promote to a project you are a member of")
    elif project:
        raise RequestValidationError("A project is named only for a promotion to project scope")
    return node


async def _joinable_project(session, access: Access, project, role) -> None:
    if not project:
        raise RequestValidationError("Choose the project to join")
    if role not in PROJECT_ROLES:
        raise RequestValidationError(f"The role must be one of: {', '.join(PROJECT_ROLES)}")
    found = await project_queries.project_by_name(session, project, access.principal.tenant_id)
    member = found is not None and await project_queries.human_membership(session, access, project)
    if found is None or (found.invite_only and not member):
        # An invite-only project is not shown to non-members, so it is not found.
        raise ProjectNotFoundError(project)
    if member:
        raise RequestValidationError(f"You are already a member of {project}")


async def _restorable_memory(session, access: Access, memory_id) -> MemoryNode:
    if memory_id is None:
        raise RequestValidationError("Choose the memory to restore")
    node = await memory_queries.get_memory_row(session, memory_id, access.principal.tenant_id)
    authored = node is not None and (node.owner_id in access.identities or node.actor_id in access.identities)
    if not authored:
        # Only your own (or your agents') memories can be asked back.
        raise MemoryNotFoundError(memory_id)
    if node.deleted_at is None and node.status != "quarantined":
        raise RequestValidationError("Only a quarantined or deleted memory can be restored")
    if node.scope == "user":
        # Moderators review restores and never see personal memories (#667).
        raise RequestValidationError("A personal memory cannot be restored through review")
    return node


def _audit(session, request: ReviewRequest, event_type: str, actor_id: str, **extra) -> None:
    """Stage the event in the change's transaction; owner_id is the requester.

    The requester sees others' events on their own requests through the audit
    read model. The scope is where the memory lived, so an event about a
    personal memory stays out of admin views.
    """
    scope = request.memory_scope or ("project" if request.kind == "project_access" else "request")
    metadata = {"request_id": str(request.id), "kind": request.kind, **extra}
    if request.project_id:
        metadata["project"] = request.project_id
    if request.target_scope:
        metadata["target_scope"] = request.target_scope
    stage_event(session, actor_id=actor_id, tenant_id=request.tenant_id, event_type=event_type, scope=scope,
                owner_id=request.requested_by, memory_id=request.memory_id, metadata=metadata)


def _is_open_request_duplicate(exc: IntegrityError) -> bool:
    """Return true only for the partial unique index protecting open requests."""
    constraint_name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    if constraint_name == "uq_review_requests_open":
        return True
    return "uq_review_requests_open" in str(exc.orig)
