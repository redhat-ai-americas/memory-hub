"""Tenant-scoped role grants for OAuth identities."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.role import RoleAssignment


async def role_directory(db: AsyncSession, tenant: str) -> list[dict[str, str | int]]:
    """Tenant-scoped grants and current role-memory counts for the directory."""
    memory_counts = (
        select(MemoryNode.scope_id.label("role_name"), func.count().label("memories"))
        .where(
            MemoryNode.tenant_id == tenant,
            MemoryNode.scope == "role",
            MemoryNode.is_current.is_(True),
            MemoryNode.deleted_at.is_(None),
        )
        .group_by(MemoryNode.scope_id)
        .subquery()
    )
    rows = await db.execute(
        select(
            RoleAssignment.role_name,
            func.count(RoleAssignment.user_id),
            func.coalesce(memory_counts.c.memories, 0),
        )
        .outerjoin(memory_counts, memory_counts.c.role_name == RoleAssignment.role_name)
        .where(RoleAssignment.tenant_id == tenant)
        .group_by(RoleAssignment.role_name, memory_counts.c.memories)
        .order_by(RoleAssignment.role_name)
    )
    return [{"name": name, "members": count, "memories": memories} for name, count, memories in rows]


async def roles_for_identity(db: AsyncSession, tenant: str, client_id: str) -> list[str]:
    rows = await db.execute(select(RoleAssignment.role_name).where(
        RoleAssignment.tenant_id == tenant, RoleAssignment.user_id == client_id,
    ).order_by(RoleAssignment.role_name))
    return list(rows.scalars())


async def roles_for_identities(db: AsyncSession, tenant: str, client_ids: list[str]) -> dict[str, list[str]]:
    """Read the role grants for a tenant's visible clients in one query."""
    if not client_ids:
        return {}
    rows = await db.execute(
        select(RoleAssignment.user_id, RoleAssignment.role_name)
        .where(RoleAssignment.tenant_id == tenant, RoleAssignment.user_id.in_(client_ids))
        .order_by(RoleAssignment.user_id, RoleAssignment.role_name)
    )
    result: dict[str, list[str]] = {client_id: [] for client_id in client_ids}
    for client_id, role_name in rows:
        result[client_id].append(role_name)
    return result


async def grant_row(db: AsyncSession, tenant: str, client_id: str, role: str, *, lock: bool = False):
    query = select(RoleAssignment).where(RoleAssignment.tenant_id == tenant,
                                         RoleAssignment.user_id == client_id,
                                         RoleAssignment.role_name == role)
    if lock:
        query = query.with_for_update()
    return (await db.execute(query)).scalar_one_or_none()
