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


async def categories(db: AsyncSession, access: Access, *, limit=8) -> list[dict]:
    """Domain counts of current visible memories; policy runs before unnest."""
    names = (select(func.unnest(MemoryNode.domains).label("name"))
             .where(*_memory_where(access)).subquery())
    rows = (await db.execute(
        select(names.c.name, func.count()).where(names.c.name.is_not(None))
        .group_by(names.c.name).order_by(func.count().desc(), names.c.name).limit(limit)
    )).all()
    return [{"name": name, "memory_count": count} for name, count in rows]


async def activity_trend(db: AsyncSession, access: Access, *, days: int) -> dict:
    """Count operations after applying the person's or service-only audit policy."""
    now = datetime.now(UTC)
    visible = (admin_audit.visible(access) if access.principal.role == "admin" else
               (AuditLog.tenant_id == access.principal.tenant_id) & audit.own_activity_clause(access))
    events = ("memory.write", "memory.update", "memory.search")
    where = (visible, AuditLog.timestamp >= now - timedelta(days=days),
             AuditLog.event_type.in_(events), AuditLog.decision == "allowed")
    day = func.date_trunc("day", AuditLog.timestamp).label("day")
    rows = (await db.execute(
        select(day,
               func.count().filter(AuditLog.event_type.in_(("memory.write", "memory.update"))).label("writes"),
               func.count().filter(AuditLog.event_type == "memory.search").label("searches"))
        .where(*where).group_by(day).order_by(day)
    )).all()
    searches_24h = (await db.execute(select(func.count()).select_from(AuditLog).where(
        visible, AuditLog.timestamp >= now - timedelta(hours=24),
        AuditLog.event_type == "memory.search", AuditLog.decision == "allowed"
    ))).scalar_one()
    return {"activity": [{"date": date.date().isoformat(), "writes": writes, "searches": searches}
                         for date, writes, searches in rows], "searches_24h": searches_24h}
