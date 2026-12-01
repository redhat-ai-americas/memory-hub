"""Personal Dreaming history and read signals from shared Core tables."""

import uuid
from datetime import datetime

from sqlalchemy import func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.knowledge import DreamRun, DreamSchedule
from memoryhub_core.models.memory import MemoryRelationship


async def schedule(db: AsyncSession, access: Access, *, lock=False):
    stmt = select(DreamSchedule).where(
        DreamSchedule.tenant_id == access.principal.tenant_id,
        DreamSchedule.user_id == access.principal.username,
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def due_schedule(db: AsyncSession, now: datetime, excluded: set[tuple[str, str]]):
    stmt = select(DreamSchedule).where(DreamSchedule.next_due_at <= now)
    if excluded:
        stmt = stmt.where(tuple_(DreamSchedule.tenant_id, DreamSchedule.user_id).not_in(excluded))
    return (await db.execute(stmt.order_by(DreamSchedule.next_due_at)
                             .with_for_update(skip_locked=True).limit(1))).scalar_one_or_none()


async def runs(db: AsyncSession, access: Access, *, limit: int = 20):
    stmt = (
        select(DreamRun)
        .where(DreamRun.tenant_id == access.principal.tenant_id,
               DreamRun.user_id == access.principal.username)
        .order_by(DreamRun.started_at.desc(), DreamRun.id.desc())
        .limit(limit)
    )
    return (await db.execute(stmt)).scalars().all()


async def run(db: AsyncSession, access: Access, run_id: uuid.UUID, *, lock=False):
    stmt = select(DreamRun).where(
        DreamRun.id == run_id, DreamRun.tenant_id == access.principal.tenant_id,
        DreamRun.user_id == access.principal.username,
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def last_reads(db: AsyncSession, access: Access, ids: list[uuid.UUID]) -> dict[uuid.UUID, object]:
    if not ids:
        return {}
    stmt = select(AuditLog.memory_id, func.max(AuditLog.timestamp)).where(
        AuditLog.tenant_id == access.principal.tenant_id,
        AuditLog.event_type == "memory.read", AuditLog.decision == "allowed",
        AuditLog.memory_id.in_(ids),
    ).group_by(AuditLog.memory_id)
    return dict((await db.execute(stmt)).all())


async def linked_pairs(db: AsyncSession, access: Access, ids: list[uuid.UUID]) -> set[frozenset[uuid.UUID]]:
    if not ids:
        return set()
    stmt = select(MemoryRelationship.source_id, MemoryRelationship.target_id).where(
        MemoryRelationship.tenant_id == access.principal.tenant_id,
        MemoryRelationship.source_id.in_(ids), MemoryRelationship.target_id.in_(ids),
        MemoryRelationship.valid_until.is_(None),
    )
    return {frozenset((source, target)) for source, target in (await db.execute(stmt)).all()}
