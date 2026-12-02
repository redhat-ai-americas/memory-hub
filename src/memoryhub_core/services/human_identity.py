"""Persist verified identity profiles without assigning dashboard roles."""

import logging
import uuid

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.human_identity import HumanIdentity
from memoryhub_core.queries.human_identity import matching_profiles

logger = logging.getLogger(__name__)


class HumanIdentityRefusedError(ValueError):
    """The external identity cannot safely inherit an existing username."""


async def check_profile_claim(
    db: AsyncSession, tenant_id: str, *, issuer: str, subject: str, username: str,
) -> HumanIdentity | None:
    """Validate a durable SSO identity before an external access grant is applied."""
    rows = await matching_profiles(db, tenant_id, issuer, subject, username)
    mine = next((row for row in rows if row.issuer == issuer and row.subject == subject), None)
    other = next((row for row in rows if row is not mine and row.username == username), None)
    if other is not None:
        logger.warning("Dashboard sign-in refused: username %r belongs to profile %s", username, other.id)
        raise HumanIdentityRefusedError("This username belongs to a different account; ask an administrator")
    if mine is not None and mine.username != username:
        logger.warning("Dashboard sign-in refused: profile %s changed username", mine.id)
        raise HumanIdentityRefusedError("Your username changed; ask an administrator to update MemoryHub")
    if mine is not None and mine.disabled_at is not None:
        raise HumanIdentityRefusedError("This account is disabled in MemoryHub")
    return mine


async def profile_for(
    db: AsyncSession,
    tenant_id: str,
    *,
    issuer: str,
    subject: str,
    username: str,
    display_name: str | None,
    refresh: bool,
) -> HumanIdentity:
    mine = await check_profile_claim(db, tenant_id, issuer=issuer, subject=subject, username=username)
    if mine is None:
        mine = HumanIdentity(
            id=str(uuid.uuid4()), tenant_id=tenant_id, issuer=issuer, subject=subject,
            username=username, display_name=display_name,
        )
        db.add(mine)
        await db.commit()
    elif refresh:
        mine.display_name = display_name
        mine.last_seen_at = func.now()
        await db.commit()
    return mine
