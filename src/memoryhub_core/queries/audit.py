"""Audit read models: who read or used a memory, a person's activity, usage.

Every audit query of the dashboard lives here, so the dashboard and MCP agree
on what an event means. In particular this module holds the one definition of
"an agent used a memory": the agent that was served the memory (a
``memory.served`` event written by MCP search) read, updated, linked or
reported it within ``USE_WINDOW`` afterwards. A memory served with its full
text needs no follow-up read, so it is never counted as skipped.

Callers pass memories they have already authorized. Person-level activity is
built only for viewers who may see it (``Access.sees_individual_activity``).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, exists, func, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.audit_events import OWNER_VISIBLE_EVENTS, READ_EVENT, SERVED_EVENT, USE_EVENTS
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.queries import admin_audit

USE_WINDOW = timedelta(minutes=30)
MAX_PAGE = 200


class ActivityHiddenError(PermissionError):
    """Per-person activity was asked for by a viewer who may not see it (#667)."""


def since(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


async def read_count(db: AsyncSession, memory_id, tenant: str):
    return (
        await db.execute(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.tenant_id == tenant,
                AuditLog.memory_id == memory_id,
                AuditLog.event_type == READ_EVENT,
                AuditLog.decision == "allowed",
            )
        )
    ).scalar_one()


async def version_ids(db: AsyncSession, memory_id: uuid.UUID, tenant: str) -> list[uuid.UUID]:
    """Every version of a memory, older and newer, including ``memory_id``."""
    older = select(MemoryNode.id, MemoryNode.previous_version_id).where(
        MemoryNode.id == memory_id, MemoryNode.tenant_id == tenant).cte("older", recursive=True)
    older = older.union_all(
        select(MemoryNode.id, MemoryNode.previous_version_id)
        .join(older, MemoryNode.id == older.c.previous_version_id)
        .where(MemoryNode.tenant_id == tenant)
    )
    newer = select(MemoryNode.id).where(
        MemoryNode.id == memory_id, MemoryNode.tenant_id == tenant).cte("newer", recursive=True)
    newer = newer.union_all(
        select(MemoryNode.id).join(newer, MemoryNode.previous_version_id == newer.c.id)
        .where(MemoryNode.tenant_id == tenant)
    )
    rows = await db.execute(union(select(older.c.id), select(newer.c.id)))
    return [row[0] for row in rows]


async def access_log(db: AsyncSession, ids: list[uuid.UUID], tenant: str, *, page: int = 1,
                     per_page: int = 50, days: int = 30) -> tuple[int, list[AuditLog]]:
    """Recent events on these memories, newest first, for viewers allowed the log."""
    per_page = min(per_page, MAX_PAGE)
    where = (AuditLog.tenant_id == tenant, AuditLog.memory_id.in_(ids),
             AuditLog.timestamp >= since(days))
    total = (await db.execute(select(func.count()).select_from(AuditLog).where(*where))).scalar_one()
    rows = (await db.execute(
        select(AuditLog).where(*where).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc())
        .offset((page - 1) * per_page).limit(per_page)
    )).scalars().all()
    return total, list(rows)


def _used(served):
    """A use of the served memory by the same agent within USE_WINDOW."""
    use = aliased(AuditLog)
    return exists().where(
        use.tenant_id == served.tenant_id,
        use.memory_id == served.memory_id,
        use.actor_id == served.actor_id,
        use.event_type.in_(USE_EVENTS),
        use.decision == "allowed",
        use.timestamp >= served.timestamp,
        use.timestamp <= served.timestamp + USE_WINDOW,
    )


def _full(served):
    return served.event_metadata["delivery"].astext == "full"


def _usage_columns(served):
    used, full = _used(served), _full(served)
    return (
        func.count().label("served"),
        func.count().filter(used).label("used"),
        func.count().filter(and_(~used, ~full)).label("skipped"),
        func.count().filter(full).label("full"),
    )


def _usage(row) -> dict:
    # Of the memories an agent had to fetch (served as a stub), the share it fetched.
    fetchable = row.used + row.skipped
    return {"served": row.served, "used": row.used, "skipped": row.skipped, "full": row.full,
            "use_rate": round(row.used / fetchable, 3) if fetchable else None}


async def memory_usage(db: AsyncSession, ids: list[uuid.UUID], tenant: str, days: int) -> dict:
    """How agents used one memory (all its versions) over the last ``days``."""
    served = aliased(AuditLog)
    row = (await db.execute(
        select(*_usage_columns(served)).where(
            served.tenant_id == tenant, served.memory_id.in_(ids), served.event_type == SERVED_EVENT,
            served.timestamp >= since(days))
    )).one()
    reads, last = (await db.execute(
        select(func.count(), func.max(AuditLog.timestamp)).where(
            AuditLog.tenant_id == tenant, AuditLog.memory_id.in_(ids), AuditLog.event_type == READ_EVENT,
            AuditLog.decision == "allowed", AuditLog.timestamp >= since(days))
    )).one()
    return {"days": days, **_usage(row), "reads": reads, "last": last}


def _summary_scope(access: Access):
    """Memories a usage summary covers: a user's own, an admin's shared scopes."""
    if access.principal.role == "admin":
        return access.clause()
    return and_(access.clause(), MemoryNode.owner_id.in_(access.identities))


async def usage_summary(db: AsyncSession, access: Access, days: int, *, top: int = 5) -> dict:
    """Agent use of the viewer's memories (user) or of the tenant's shared memories (admin).

    Counts only, by memory: no agent or person appears, so an admin summary
    shows no individual activity.
    """
    tenant = access.principal.tenant_id
    served = aliased(AuditLog)
    covered = (
        select(served.id)
        .join(MemoryNode, MemoryNode.id == served.memory_id)
        .where(served.tenant_id == tenant, served.event_type == SERVED_EVENT, served.timestamp >= since(days),
               MemoryNode.tenant_id == tenant, _summary_scope(access))
    )
    counted = aliased(AuditLog)
    in_scope = counted.id.in_(covered)
    row = (await db.execute(
        select(*_usage_columns(counted), func.count(func.distinct(counted.memory_id)).label("memories"))
        .where(in_scope)
    )).one()
    skipped = func.count().filter(and_(~_used(counted), ~_full(counted)))
    per_memory = (await db.execute(
        select(counted.memory_id, *_usage_columns(counted)).where(in_scope)
        .group_by(counted.memory_id).having(skipped > 0).order_by(skipped.desc()).limit(top)
    )).all()
    nodes = {}
    if per_memory:
        nodes = {n.id: n for n in (await db.execute(
            select(MemoryNode).where(MemoryNode.id.in_([r.memory_id for r in per_memory]))
        )).scalars()}
    skipped_most = []
    for r in per_memory:
        node = nodes.get(r.memory_id)
        if node is None:
            continue
        redacted = access.hides_content(node)
        skipped_most.append({"id": node.id, "stub": None if redacted else node.stub, "scope": node.scope,
                             "weight": node.weight, **_usage(r), "redacted": redacted})
    return {"days": days, **_usage(row), "memories_served": row.memories, "skipped_most": skipped_most}


async def service_usage_summary(db: AsyncSession, access: Access, days: int) -> dict:
    """Aggregate only unbound service agents' visible shared-memory deliveries.

    The same served/used definition as ``usage_summary`` applies, but the
    admin audit predicate runs before counting so personal agents contribute
    neither events nor rates.
    """
    if access.principal.role != "admin":
        raise ActivityHiddenError("Service usage is for platform admins")
    tenant = access.principal.tenant_id
    visible_ids = (select(AuditLog.id)
                   .join(MemoryNode, MemoryNode.id == AuditLog.memory_id)
                   .where(admin_audit.visible(access), admin_audit.service_identity(AuditLog.actor_id, tenant),
                          AuditLog.event_type == SERVED_EVENT, AuditLog.decision == "allowed",
                          AuditLog.timestamp >= since(days), MemoryNode.tenant_id == tenant, access.clause()))
    served = aliased(AuditLog)
    row = (await db.execute(
        select(*_usage_columns(served), func.count(func.distinct(served.memory_id)).label("memories"))
        .where(served.id.in_(visible_ids))
    )).one()
    return {"days": days, **_usage(row), "memories_served": row.memories}


def own_activity_clause(access: Access):
    identities = access.identities
    return or_(
        AuditLog.actor_id.in_(identities),
        AuditLog.driver_id.in_(identities),
        and_(AuditLog.owner_id == access.principal.username, AuditLog.event_type.in_(OWNER_VISIBLE_EVENTS)),
    )


async def activity(db: AsyncSession, access: Access, *, days: int, event_types: list[str] | None = None,
                   decision: str | None = None, page: int = 1, per_page: int = 50) -> dict:
    """What the person and their agents did, plus others' actions on the person's own requests."""
    if not access.sees_individual_activity:
        raise ActivityHiddenError("Per-person activity is not available to admins")
    per_page = min(per_page, MAX_PAGE)
    visible = and_(AuditLog.tenant_id == access.principal.tenant_id, AuditLog.timestamp >= since(days),
                   own_activity_clause(access))
    where = [visible]
    if event_types:
        where.append(AuditLog.event_type.in_(event_types))
    if decision:
        where.append(AuditLog.decision == decision)
    total = (await db.execute(select(func.count()).select_from(AuditLog).where(*where))).scalar_one()
    rows = (await db.execute(
        select(AuditLog).where(*where).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc())
        .offset((page - 1) * per_page).limit(per_page)
    )).scalars().all()
    event_type_facets = (await db.execute(
        select(AuditLog.event_type).where(visible).group_by(AuditLog.event_type).order_by(AuditLog.event_type)
    )).scalars().all()
    denied = (await db.execute(
        select(func.count()).select_from(AuditLog).where(visible, AuditLog.decision == "denied")
    )).scalar_one()
    actor_rows = (await db.execute(
        select(AuditLog.actor_id, func.count().label("count"), func.max(AuditLog.timestamp).label("last"))
        .where(*where).group_by(AuditLog.actor_id)
        .order_by(func.count().desc(), AuditLog.actor_id).limit(10)
    )).all()
    by_actor = [{"actor_id": actor, "count": count, "last": last} for actor, count, last in actor_rows]
    return {"total": total, "items": list(rows), "event_types": list(event_type_facets), "denied_total": denied,
            "by_actor": by_actor, "other_actor_events": total - sum(row["count"] for row in by_actor),
            "page": page, "per_page": per_page}


async def reads_of_mine(db: AsyncSession, access: Access, *, days: int, others_only: bool = True,
                        events: int = 50, top: int = 5) -> dict:
    """Who read the memories the person or their agents own, grouped by reader."""
    if not access.sees_individual_activity:
        raise ActivityHiddenError("Per-person activity is not available to admins")
    tenant = access.principal.tenant_id
    owned = select(MemoryNode.id).where(MemoryNode.tenant_id == tenant, MemoryNode.owner_id.in_(access.identities))
    where = [AuditLog.tenant_id == tenant, AuditLog.event_type == READ_EVENT, AuditLog.timestamp >= since(days),
             AuditLog.memory_id.in_(owned)]
    if others_only:
        where.append(AuditLog.actor_id.not_in(access.identities))
    readers = (await db.execute(
        select(AuditLog.actor_id, func.max(AuditLog.driver_id).label("driver_id"),
               func.count().filter(AuditLog.decision == "allowed").label("count"),
               func.count().filter(AuditLog.decision == "denied").label("denied"),
               func.max(AuditLog.timestamp).label("last"),
               func.count(func.distinct(AuditLog.memory_id)).label("memories"),
               func.bool_or(AuditLog.event_metadata["origin"].astext == "dashboard").label("via_dashboard"))
        .where(*where).group_by(AuditLog.actor_id).order_by(func.max(AuditLog.timestamp).desc())
    )).all()
    top_rows = (await db.execute(
        select(AuditLog.memory_id, func.count().label("count"))
        .where(*where, AuditLog.decision == "allowed").group_by(AuditLog.memory_id)
        .order_by(func.count().desc()).limit(top)
    )).all()
    recent = (await db.execute(
        select(AuditLog).where(*where).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).limit(events)
    )).scalars().all()
    ids = {r.memory_id for r in top_rows} | {e.memory_id for e in recent}
    nodes = {}
    if ids:
        nodes = {n.id: n for n in (await db.execute(select(MemoryNode).where(MemoryNode.id.in_(ids)))).scalars()}
    personal = (await db.execute(
        select(func.count()).select_from(AuditLog).join(MemoryNode, MemoryNode.id == AuditLog.memory_id)
        .where(*where, AuditLog.decision == "allowed", MemoryNode.scope == "user",
               AuditLog.actor_id.not_in(access.identities))
    )).scalar_one()
    return {
        "readers": list(readers),
        "top": [(nodes.get(r.memory_id), r.count) for r in top_rows],
        "events": [(e, nodes.get(e.memory_id)) for e in recent],
        "reads_by_others": sum(r.count for r in readers if r.actor_id not in access.identities),
        "personal_by_others": personal,
    }
