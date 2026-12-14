"""Overview aggregates with the same visibility rules as browse and audit."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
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


def _floor_bucket(value: datetime, precision: str) -> datetime:
    """Floor a timestamp to the UTC boundary used by activity aggregation."""
    value = value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if precision == "minute":
        return value.replace(second=0, microsecond=0)
    if precision == "hour":
        return value.replace(minute=0, second=0, microsecond=0)
    if precision == "day":
        return value.replace(hour=0, minute=0, second=0, microsecond=0)
    start = value.replace(hour=0, minute=0, second=0, microsecond=0)
    return start - timedelta(days=start.weekday())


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
    # Group in UTC explicitly so the bucket date and the browser's axis label
    # describe the same calendar day regardless of the database session zone.
    bucket = func.date_trunc(precision, func.timezone("UTC", AuditLog.timestamp)).label("bucket")
    rows = (await db.execute(
        select(bucket,
               func.count().filter(AuditLog.event_type.in_(("memory.write", "memory.update"))).label("writes"),
               func.count().filter(AuditLog.event_type == "memory.search").label("searches"))
        .where(*where).group_by(bucket).order_by(bucket)
    )).all()
    counts = {
        _floor_bucket(date, precision): (int(writes), int(searches))
        for date, writes, searches in rows
    }
    if window is None:
        first_bucket = min(counts) if counts else None
    else:
        first_bucket = _floor_bucket(now - window, precision)
    last_bucket = _floor_bucket(now, precision)
    if first_bucket is None:
        buckets = []
    else:
        step = timedelta(seconds=bucket_seconds)
        buckets = []
        current = first_bucket
        while current <= last_bucket:
            writes, searches = counts.get(current, (0, 0))
            buckets.append({"date": current.isoformat(), "writes": writes, "searches": searches})
            current += step
    searches_24h = (await db.execute(select(func.count()).select_from(AuditLog).where(
        visible, AuditLog.timestamp >= now - timedelta(hours=24),
        AuditLog.event_type == "memory.search", AuditLog.decision == "allowed"
    ))).scalar_one()
    return {"activity": buckets, "searches_24h": searches_24h, "bucket_seconds": bucket_seconds}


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
    visible_nodes = {}
    if memory_ids:
        visible_clause = access.clause()
        if access.principal.role == "user":
            visible_clause = or_(visible_clause, access.deleted_personal_content_clause())
        visible_nodes = {node.id: node for node in (await db.execute(
            select(MemoryNode).where(MemoryNode.id.in_(memory_ids), visible_clause)
        )).scalars()}

    # Older dashboard writes were audited before the memory was created, so
    # those immutable audit rows have no memory_id. Recover only a unique,
    # close timestamp match from the same actor, owner and scope; ambiguous
    # rows remain unlinked instead of risking a wrong memory reference.
    legacy_events = [
        event for event in events
        if event.memory_id is None
        and event.event_type == "memory.write"
        and event.decision == "allowed"
        and event.owner_id in access.identities
        and "scope_id" in (event.event_metadata or {})
    ]
    legacy_nodes = {}
    if legacy_events:
        earliest = min(event.timestamp for event in legacy_events) - timedelta(seconds=5)
        latest = max(event.timestamp for event in legacy_events) + timedelta(seconds=5)
        candidates = (await db.execute(select(MemoryNode).where(
            MemoryNode.tenant_id == access.principal.tenant_id,
            MemoryNode.owner_id.in_({event.owner_id for event in legacy_events}),
            MemoryNode.actor_id.in_({event.actor_id for event in legacy_events}),
            MemoryNode.scope.in_({event.scope for event in legacy_events}),
            MemoryNode.created_at >= earliest,
            MemoryNode.created_at <= latest,
            MemoryNode.is_current.is_(True),
            MemoryNode.deleted_at.is_(None),
            access.clause(),
        ))).scalars().all()
        event_groups = {}
        node_groups = {}
        for event in legacy_events:
            metadata = event.event_metadata or {}
            key = (event.actor_id, event.owner_id, event.scope, metadata["scope_id"])
            event_groups.setdefault(key, []).append(event)
        for node in candidates:
            key = (node.actor_id, node.owner_id, node.scope, node.scope_id)
            node_groups.setdefault(key, []).append(node)

        for key, grouped_events in event_groups.items():
            grouped_nodes = node_groups.get(key, [])
            if not grouped_nodes:
                continue
            event_best = {}
            for event in grouped_events:
                ranked = sorted(
                    ((abs((node.created_at - event.timestamp).total_seconds()), node) for node in grouped_nodes),
                    key=lambda pair: pair[0],
                )
                if not ranked or ranked[0][0] > 5:
                    continue
                if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < 0.02:
                    continue
                event_best[event.id] = ranked[0][1]

            node_best = {}
            for node in grouped_nodes:
                ranked = sorted(
                    ((abs((node.created_at - event.timestamp).total_seconds()), event) for event in grouped_events),
                    key=lambda pair: pair[0],
                )
                if not ranked or ranked[0][0] > 5:
                    continue
                if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < 0.02:
                    continue
                node_best[node.id] = ranked[0][1].id

            for event_id, node in event_best.items():
                if node_best.get(node.id) == event_id:
                    legacy_nodes[event_id] = node

    recent = []
    for event in events:
        node = visible_nodes.get(event.memory_id) if event.memory_id is not None else legacy_nodes.get(event.id)
        recent.append({
            "id": event.id, "timestamp": event.timestamp, "event_type": event.event_type,
            "actor_id": event.actor_id, "scope": event.scope,
            "memory_id": str(node.id) if node is not None else None,
            "memory_stub": node.stub if node is not None and access.can_see_content(node) else None,
            "decision": event.decision,
        })
    return recent
