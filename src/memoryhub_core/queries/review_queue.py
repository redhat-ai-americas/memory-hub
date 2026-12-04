"""Review queue reads: the requests a reviewer may decide, and their history.

Every read applies ``Access.review_request_clause`` in SQL, so a reviewer
never receives a request they may not decide. Personal memories are never
loaded into the review response, even when an Admin may decide publication
at the owner's request (#667). Contradiction reports are listed in
the queue through their own query and keep their own review path (#738).
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.requests import REQUEST_KINDS, ReviewRequest
from memoryhub_core.queries import contradictions as contradiction_queries

QUEUE_STATES = ("open", "decided", "withdrawn", "all")
ASSIGNED_FILTERS = ("me", "unassigned", "others")
MAX_PAGE = 200


def _filtered(access: Access, *, kinds=None, state="open", assigned=None, project=None,
              memory_status=None):
    stmt = select(ReviewRequest).where(access.review_request_clause(ReviewRequest))
    if kinds:
        stmt = stmt.where(ReviewRequest.kind.in_(kinds))
    if state != "all":
        stmt = stmt.where(ReviewRequest.state == state)
    if assigned == "me":
        stmt = stmt.where(ReviewRequest.assigned_to == access.principal.username)
    elif assigned == "unassigned":
        stmt = stmt.where(ReviewRequest.assigned_to.is_(None))
    elif assigned == "others":
        stmt = stmt.where(ReviewRequest.assigned_to.is_not(None),
                          ReviewRequest.assigned_to != access.principal.username)
    if project:
        stmt = stmt.where(or_(
            ReviewRequest.project_id == project,
            ReviewRequest.target_scope_id == project,
            ReviewRequest.memory_scope_id == project,
        ))
    if memory_status:
        stmt = stmt.where(ReviewRequest.kind == "restore", select(MemoryNode.id).where(
            MemoryNode.id == ReviewRequest.memory_id,
            MemoryNode.tenant_id == ReviewRequest.tenant_id,
            MemoryNode.status == memory_status,
            MemoryNode.deleted_at.is_(None),
        ).exists())
    return stmt


async def queue(db: AsyncSession, access: Access, *, kinds: list[str] | None = None, state: str = "open",
                assigned: str | None = None, project: str | None = None, page: int = 1,
                per_page: int = 50, memory_status: str | None = None) -> tuple[int, list[ReviewRequest]]:
    """Requests the reviewer may decide, oldest open first (newest first for history)."""
    per_page = min(per_page, MAX_PAGE)
    stmt = _filtered(access, kinds=kinds, state=state, assigned=assigned, project=project,
                     memory_status=memory_status)
    total = (await db.execute(stmt.with_only_columns(func.count()).order_by(None))).scalar_one()
    order = (ReviewRequest.created_at.asc(),) if state == "open" else (ReviewRequest.updated_at.desc(),)
    rows = (await db.execute(stmt.order_by(*order, ReviewRequest.id).offset((page - 1) * per_page)
                             .limit(per_page))).scalars().all()
    return total, list(rows)


async def open_counts(db: AsyncSession, access: Access) -> dict[str, int]:
    """Open requests per kind that the reviewer may decide."""
    rows = (await db.execute(
        select(ReviewRequest.kind, func.count())
        .where(access.review_request_clause(ReviewRequest), ReviewRequest.state == "open")
        .group_by(ReviewRequest.kind)
    )).all()
    counts = dict.fromkeys(REQUEST_KINDS, 0)
    counts.update({kind: count for kind, count in rows})
    return counts


async def assigned_to_me_count(db: AsyncSession, access: Access) -> int:
    """Open, reviewable requests currently assigned to this reviewer."""
    stmt = _filtered(access, state="open", assigned="me")
    return (await db.execute(stmt.with_only_columns(func.count()).order_by(None))).scalar_one()


async def quarantine_followup_count(db: AsyncSession, access: Access) -> int:
    """Open restore requests for currently quarantined memories, with the same reviewer rule."""
    stmt = _filtered(access, kinds=["restore"], memory_status="quarantined")
    return (await db.execute(stmt.with_only_columns(func.count()).order_by(None))).scalar_one()


async def reviewable_request(db: AsyncSession, access: Access, request_id: uuid.UUID):
    """One request the reviewer may decide, in any state, or None."""
    return (await db.execute(
        select(ReviewRequest).where(ReviewRequest.id == request_id, access.review_request_clause(ReviewRequest))
    )).scalar_one_or_none()


async def request_memories(db: AsyncSession, access: Access, requests: list[ReviewRequest]) -> dict:
    """Load only memories that the reviewer may see in a review response."""
    ids = {r.memory_id for r in requests if r.memory_id is not None and r.memory_scope != "user"}
    if not ids:
        return {}
    rows = await db.execute(select(MemoryNode).where(MemoryNode.id.in_(ids),
                                                     access.content_clause(MemoryNode)))
    return {node.id: node for node in rows.scalars()}


async def history(db: AsyncSession, request: ReviewRequest) -> list[AuditLog]:
    """The request's audit trail (created, read, assigned, decided...), oldest first."""
    return list((await db.execute(
        select(AuditLog).where(
            AuditLog.tenant_id == request.tenant_id,
            AuditLog.event_type.like("request.%"),
            AuditLog.event_metadata["request_id"].astext == str(request.id),
        ).order_by(AuditLog.timestamp, AuditLog.id)
    )).scalars().all())


async def open_contradictions(db: AsyncSession, access: Access) -> list:
    """Unresolved contradiction reports the reviewer may resolve on the existing path (#738)."""
    reports = await contradiction_queries.list_reports(db, access, resolved=False)
    return [r for r in reports if access.can_review(r.__dict__["memory"])]
