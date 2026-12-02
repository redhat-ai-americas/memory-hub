"""Tenant-scoped role grants for OAuth identities."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.role import RoleAssignment


async def role_names(db: AsyncSession, tenant: str) -> list[str]:
    rows = await db.execute(select(RoleAssignment.role_name).where(RoleAssignment.tenant_id == tenant)
                            .distinct().order_by(RoleAssignment.role_name))
    return list(rows.scalars())


async def roles_for_identity(db: AsyncSession, tenant: str, client_id: str) -> list[str]:
    rows = await db.execute(select(RoleAssignment.role_name).where(
        RoleAssignment.tenant_id == tenant, RoleAssignment.user_id == client_id,
    ).order_by(RoleAssignment.role_name))
    return list(rows.scalars())


async def grant_row(db: AsyncSession, tenant: str, client_id: str, role: str, *, lock: bool = False):
    query = select(RoleAssignment).where(RoleAssignment.tenant_id == tenant,
                                         RoleAssignment.user_id == client_id,
                                         RoleAssignment.role_name == role)
    if lock:
        query = query.with_for_update()
    return (await db.execute(query)).scalar_one_or_none()
