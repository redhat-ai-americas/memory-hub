"""Memory quota counts shared by enforcement and dashboard reporting."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.memory import MemoryNode


async def current_roots(db: AsyncSession, tenant_id: str, *, project: str | None = None) -> int:
    """Count the records to which tenant or project quotas apply."""
    statement = select(func.count()).select_from(MemoryNode).where(
        MemoryNode.tenant_id == tenant_id,
        MemoryNode.deleted_at.is_(None),
        MemoryNode.is_current.is_(True),
        MemoryNode.parent_id.is_(None),
    )
    if project is not None:
        statement = statement.where(MemoryNode.scope == "project", MemoryNode.scope_id == project)
    return (await db.execute(statement)).scalar_one()
