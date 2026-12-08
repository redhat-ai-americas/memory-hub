"""Narrow last-call projection for the tenant identity directory."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.audit import AuditLog


async def last_calls_by_actor(db: AsyncSession, tenant_id: str, usernames: list[str]) -> dict[str, datetime]:
    """Return one timestamp per requested human, without event details or counts."""
    if not usernames:
        return {}
    rows = await db.execute(
        select(AuditLog.actor_id, func.max(AuditLog.timestamp))
        .where(
            AuditLog.tenant_id == tenant_id,
            AuditLog.actor_id.in_(usernames),
        )
        .group_by(AuditLog.actor_id)
    )
    return dict(rows.all())
