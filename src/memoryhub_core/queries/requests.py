"""Request reads and locks shared by the dashboard, the review queue and MCP.

A request is visible to the person who submitted it. Reviewers read requests
through the review queue (its own module), never through these requester
reads. Every read here filters by tenant and requester in SQL.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.requests import REQUEST_STATES, ReviewRequest
from memoryhub_core.queries import personal_sharing as sharing_queries


def _mine(access: Access):
    return (ReviewRequest.tenant_id == access.principal.tenant_id,
            ReviewRequest.requested_by == access.principal.username)


async def request_row(db: AsyncSession, request_id: uuid.UUID, tenant: str, *, lock: bool = False):
    """One request in the tenant. ``lock`` takes the row lock a state change needs."""
    stmt = select(ReviewRequest).where(ReviewRequest.id == request_id, ReviewRequest.tenant_id == tenant)
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def my_request(db: AsyncSession, access: Access, request_id: uuid.UUID):
    """The caller's own request, or None (another person's request is not found)."""
    return (await db.execute(select(ReviewRequest).where(ReviewRequest.id == request_id, *_mine(access)))
            ).scalar_one_or_none()


async def my_requests(db: AsyncSession, access: Access, *, state: str | None = None) -> list[ReviewRequest]:
    """The caller's requests, newest first."""
    stmt = select(ReviewRequest).where(*_mine(access))
    if state is not None:
        stmt = stmt.where(ReviewRequest.state == state)
    return list((await db.execute(stmt.order_by(ReviewRequest.created_at.desc(), ReviewRequest.id))).scalars())


async def my_state_counts(db: AsyncSession, access: Access) -> dict[str, int]:
    rows = (await db.execute(
        select(ReviewRequest.state, func.count()).where(*_mine(access)).group_by(ReviewRequest.state)
    )).all()
    counts = dict.fromkeys(REQUEST_STATES, 0)
    counts.update({state: count for state, count in rows})
    return counts


async def open_duplicate(db: AsyncSession, tenant: str, requested_by: str, kind: str, dedupe_key: str):
    """The open request that is the same ask, if any."""
    return (await db.execute(select(ReviewRequest.id).where(
        ReviewRequest.tenant_id == tenant, ReviewRequest.requested_by == requested_by,
        ReviewRequest.kind == kind, ReviewRequest.dedupe_key == dedupe_key, ReviewRequest.state == "open",
    ))).scalar_one_or_none()


async def request_memories(db: AsyncSession, access: Access, requests: list[ReviewRequest]) -> dict:
    """The memory of each request, where the requester may still see what it says.

    A requester sees the memory when they may read it now, or when they or
    their agents wrote it: a restore request is about the person's own
    quarantined or deleted memory, which ``can_read`` no longer allows.
    Anything else is left out, so a request never reveals a memory the
    requester lost access to.
    """
    ids = {r.memory_id for r in requests if r.memory_id is not None}
    if not ids:
        return {}
    nodes = (await db.execute(
        select(MemoryNode).where(MemoryNode.id.in_(ids), MemoryNode.tenant_id == access.principal.tenant_id)
    )).scalars()
    identities = access.identities
    invited = await sharing_queries.invited_memory_ids(db, access, ids)
    return {
        node.id: node for node in nodes
        if access.can_see_content(node) or node.owner_id in identities or node.actor_id in identities
        or node.id in invited
    }
