"""Connection-check history for one person, stored in the append-only audit log."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.audit import AuditLog


async def recent(db: AsyncSession, access: Access, *, limit: int = 20) -> list[dict]:
    rows = (await db.execute(
        select(AuditLog.event_metadata).where(
            AuditLog.tenant_id == access.principal.tenant_id,
            AuditLog.actor_id == access.principal.username,
            AuditLog.owner_id == access.principal.username,
            AuditLog.event_type == "connection.checked",
        ).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).limit(limit)
    )).scalars().all()
    return [row["result"] for row in rows if isinstance(row, dict) and isinstance(row.get("result"), dict)]
