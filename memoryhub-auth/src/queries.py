"""Shared auth-service reads for client credentials."""

from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import ApiKey, OAuthClient


async def active_client_for_key(
    session: AsyncSession, key_hash: str, *, tenant_id: str | None = None,
) -> tuple[OAuthClient, ApiKey | None] | None:
    """Resolve a legacy or stand-alone key using the same active-key policy."""
    client_stmt = select(OAuthClient).where(OAuthClient.api_key_hash == key_hash, OAuthClient.active)
    if tenant_id is not None:
        client_stmt = client_stmt.where(OAuthClient.tenant_id == tenant_id)
    client = (await session.execute(client_stmt)).scalar_one_or_none()
    if client is not None:
        return client, None

    now = datetime.now(UTC)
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
