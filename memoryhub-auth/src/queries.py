"""Shared auth-service reads for client credentials."""

from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import ApiKey, OAuthClient


async def active_client_for_key(
    session: AsyncSession, key_hash: str, *, tenant_id: str | None = None,
) -> tuple[OAuthClient, ApiKey | None] | None:
    """Resolve a legacy or stand-alone key using the same active-key policy."""
    now = datetime.now(UTC)
    client_stmt = select(OAuthClient).where(
        OAuthClient.api_key_hash == key_hash, OAuthClient.active,
        or_(OAuthClient.api_key_expires_at.is_(None), OAuthClient.api_key_expires_at > now),
    )
    if tenant_id is not None:
        client_stmt = client_stmt.where(OAuthClient.tenant_id == tenant_id)
    client = (await session.execute(client_stmt)).scalar_one_or_none()
    if client is not None:
        return client, None

    key_stmt = (
        select(OAuthClient, ApiKey)
        .join(ApiKey, ApiKey.client_id == OAuthClient.client_id)
        .where(
            ApiKey.key_hash == key_hash, ApiKey.revoked_at.is_(None),
            or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now), OAuthClient.active,
        )
    )
    if tenant_id is not None:
        key_stmt = key_stmt.where(OAuthClient.tenant_id == tenant_id)
    return (await session.execute(key_stmt)).one_or_none()


async def service_keys_page(
    session: AsyncSession, tenant_id: str, *, limit: int, offset: int,
) -> tuple[int, list[tuple[ApiKey, OAuthClient]]]:
    """List only service-client keys, scoped before counting and pagination."""
    conditions = (
        ApiKey.tenant_id == tenant_id,
        OAuthClient.tenant_id == tenant_id,
        OAuthClient.identity_type == "service",
        ApiKey.revoked_at.is_(None),
    )
    visible = (
        select(ApiKey, OAuthClient)
        .join(OAuthClient, OAuthClient.client_id == ApiKey.client_id)
        .where(*conditions)
    )
    total = (await session.execute(
        select(func.count()).select_from(ApiKey)
        .join(OAuthClient, OAuthClient.client_id == ApiKey.client_id)
        .where(*conditions)
    )).scalar_one()
    rows = await session.execute(
        visible.order_by(ApiKey.created_at.desc(), ApiKey.id.desc()).limit(limit).offset(offset)
    )
    return total, [(key, client) for key, client in rows]
