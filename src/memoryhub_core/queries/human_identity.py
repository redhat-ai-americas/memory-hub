"""Shared lookup for dashboard human identities."""

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.human_identity import HumanIdentity


async def matching_profiles(
    db: AsyncSession, tenant_id: str, issuer: str, subject: str, username: str,
) -> list[HumanIdentity]:
    rows = await db.execute(select(HumanIdentity).where(
        HumanIdentity.tenant_id == tenant_id,
        or_(
            and_(HumanIdentity.issuer == issuer, HumanIdentity.subject == subject),
            HumanIdentity.username == username,
        ),
    ))
    return list(rows.scalars().all())


async def active_usernames(db: AsyncSession, tenant_id: str) -> set[str]:
    """Verified, enabled people eligible for owner assignment in this tenant."""
    rows = await db.execute(select(HumanIdentity.username).where(
        HumanIdentity.tenant_id == tenant_id,
        HumanIdentity.disabled_at.is_(None),
    ))
    return set(rows.scalars().all())


async def tenant_profiles(db: AsyncSession, tenant_id: str) -> list[HumanIdentity]:
    """Return profiles without memory or activity joins."""
    rows = await db.execute(select(HumanIdentity).where(
        HumanIdentity.tenant_id == tenant_id,
    ).order_by(HumanIdentity.username))
    return list(rows.scalars().all())


async def locked_profile(db: AsyncSession, tenant_id: str, profile_id: str) -> HumanIdentity | None:
    rows = await db.execute(select(HumanIdentity).where(
        HumanIdentity.tenant_id == tenant_id,
        HumanIdentity.id == profile_id,
    ).with_for_update())
    return rows.scalar_one_or_none()
