"""Tenant-scoped invitation reads and locks."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.dashboard_invite import DashboardInvite


async def list_for_tenant(db: AsyncSession, tenant_id: str) -> list[DashboardInvite]:
    return list((await db.execute(
        select(DashboardInvite).where(DashboardInvite.tenant_id == tenant_id)
        .order_by(DashboardInvite.created_at.desc(), DashboardInvite.id.desc()).limit(100)
    )).scalars())


async def by_id(db: AsyncSession, tenant_id: str, invite_id: uuid.UUID, *, lock=False) -> DashboardInvite | None:
    stmt = select(DashboardInvite).where(DashboardInvite.tenant_id == tenant_id, DashboardInvite.id == invite_id)
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def by_token_hash(db: AsyncSession, tenant_id: str, token_hash: str, *, lock=False) -> DashboardInvite | None:
    stmt = select(DashboardInvite).where(
        DashboardInvite.tenant_id == tenant_id, DashboardInvite.token_hash == token_hash,
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()
