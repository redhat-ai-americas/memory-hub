"""Overview aggregates with the same visibility rules as browse and audit."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.queries import admin_audit, audit


def _memory_where(access: Access):
    return (MemoryNode.tenant_id == access.principal.tenant_id,
            MemoryNode.is_current.is_(True), MemoryNode.deleted_at.is_(None), access.clause())


async def memory_trend(db: AsyncSession, access: Access) -> dict:
    """Count current visible memories and their creation in two 7-day windows."""
    now = datetime.now(UTC)
    row = (await db.execute(select(
        func.count(),
        func.count().filter(MemoryNode.created_at >= now - timedelta(days=7)),
        func.count().filter(MemoryNode.created_at >= now - timedelta(days=14),
                            MemoryNode.created_at < now - timedelta(days=7)),
    ).where(*_memory_where(access)))).one()
    return {"current": row[0], "new_7d": row[1], "previous_7d": row[2]}


async def categories(db: AsyncSession, access: Access, *, limit=8) -> dict:
    """Aggregate visible domain-tag assignments and report totals for the full set.

    Domains are crosscutting tags stored on memories, not a separate category
    registry. Count each (memory, tag) pair once, even if a malformed legacy
    row repeats a tag. Apply tenant and visibility predicates before unnesting
    so hidden personal memories never affect names, counts, or shares.
    """
    assignments = (
        select(
            MemoryNode.id.label("memory_id"),
            func.unnest(MemoryNode.domains).label("name"),
        )
        .where(*_memory_where(access))
        .distinct()
        .subquery()
    )
    grouped = (
        select(assignments.c.name, func.count().label("memory_count"))
        .where(
            assignments.c.name.is_not(None),
            func.length(func.trim(assignments.c.name)) > 0,
        )
        .group_by(assignments.c.name)
        .subquery()
    )
    totals = (await db.execute(
        select(func.coalesce(func.sum(grouped.c.memory_count), 0), func.count())
        .select_from(grouped)
    )).one()
    rows = (await db.execute(
        select(grouped.c.name, grouped.c.memory_count)
        .order_by(grouped.c.memory_count.desc(), grouped.c.name.asc())
        .limit(limit)
    )).all()
    return {
        "items": [{"name": name, "memory_count": count} for name, count in rows],
        "assignments_total": int(totals[0]),
        "names_total": int(totals[1]),
    }


ACTIVITY_WINDOWS = {
    "1h": (timedelta(hours=1), "minute", 60),
    "12h": (timedelta(hours=12), "hour", 3600),
    "1d": (timedelta(days=1), "hour", 3600),
    "7d": (timedelta(days=7), "day", 86400),
    "30d": (timedelta(days=30), "day", 86400),
    "all": (None, "week", 7 * 86400),
}


def _audit_where(access: Access):
    """Use the same visibility predicate as the audit pages before aggregation."""
    return (admin_audit.visible(access) if access.principal.role == "admin" else
            (AuditLog.tenant_id == access.principal.tenant_id) & audit.own_activity_clause(access))


async def activity_trend(db: AsyncSession, access: Access, *, days: int = 7, period: str | None = None,
                         retention_days: int | None = None) -> dict:
    """Count operations after applying the person's or service-only audit policy."""
    now = datetime.now(UTC)
    visible = _audit_where(access)
    window, precision, bucket_seconds = ACTIVITY_WINDOWS[period or f"{days}d"]
    events = ("memory.write", "memory.update", "memory.search")
    where = [visible, AuditLog.event_type.in_(events), AuditLog.decision == "allowed"]
    if retention_days is not None:
        window = min(window, timedelta(days=retention_days)) if window is not None else timedelta(days=retention_days)
    if window is not None:
        where.append(AuditLog.timestamp >= now - window)
    bucket = func.date_trunc(precision, AuditLog.timestamp).label("bucket")
    rows = (await db.execute(
        select(bucket,
               func.count().filter(AuditLog.event_type.in_(("memory.write", "memory.update"))).label("writes"),
               func.count().filter(AuditLog.event_type == "memory.search").label("searches"))
        .where(*where).group_by(bucket).order_by(bucket)
    )).all()
    searches_24h = (await db.execute(select(func.count()).select_from(AuditLog).where(
        visible, AuditLog.timestamp >= now - timedelta(hours=24),
        AuditLog.event_type == "memory.search", AuditLog.decision == "allowed"
    ))).scalar_one()
    return {"activity": [{"date": date.isoformat(), "writes": writes, "searches": searches}
                         for date, writes, searches in rows], "searches_24h": searches_24h,
            "bucket_seconds": bucket_seconds}


async def actor_activity(db: AsyncSession, access: Access, *, period: str = "7d",
                         retention_days: int | None = None) -> list[dict]:
    """Rank only service identities and the admin's own actions; no person is counted."""
    if access.principal.role != "admin":
        return []
    window = ACTIVITY_WINDOWS[period][0]
    if retention_days is not None:
        window = min(window, timedelta(days=retention_days)) if window is not None else timedelta(days=retention_days)
    where = [admin_audit.visible(access), AuditLog.decision == "allowed",
             AuditLog.event_type.in_(("memory.write", "memory.update", "memory.search"))]
    if window is not None:
        where.append(AuditLog.timestamp >= datetime.now(UTC) - window)
    rows = (await db.execute(
        select(AuditLog.actor_id,
               func.count().filter(AuditLog.event_type.in_(("memory.write", "memory.update"))),
               func.count().filter(AuditLog.event_type == "memory.search"))
        .where(*where).group_by(AuditLog.actor_id)
        .order_by(func.count().desc(), AuditLog.actor_id)
    )).all()
    return [{"actor": actor, "kind": "self" if actor == access.principal.username else "service",
             "writes": writes, "searches": searches} for actor, writes, searches in rows]


async def policy_blocks(db: AsyncSession, access: Access, *, retention_days: int) -> int:
    """Denied writes visible under the same audit rule as the overview chart."""
    return (await db.execute(select(func.count()).select_from(AuditLog).where(
        _audit_where(access), AuditLog.event_type == "memory.write", AuditLog.decision == "denied",
        AuditLog.timestamp >= datetime.now(UTC) - timedelta(days=min(7, retention_days))
    ))).scalar_one()


async def personal_recent(db: AsyncSession, access: Access, *, retention_days: int, limit: int = 5) -> list[dict]:
    """Recent visible activity, with links only to memories the person may read."""
    if access.principal.role != "user":
        return []
    page = await audit.activity(db, access, days=min(7, retention_days), per_page=limit)
    events = page["items"]
    memory_ids = {event.memory_id for event in events if event.memory_id is not None}
    visible_ids = set()
    if memory_ids:
        visible_ids = set((await db.execute(
            select(MemoryNode.id).where(MemoryNode.id.in_(memory_ids), access.clause())
        )).scalars())
    return [{"id": event.id, "timestamp": event.timestamp, "event_type": event.event_type,
             "actor_id": event.actor_id, "scope": event.scope,
             "memory_id": str(event.memory_id) if event.memory_id in visible_ids else None,
             "decision": event.decision} for event in events]
