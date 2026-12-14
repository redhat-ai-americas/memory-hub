"""HTTP mapping for the Core human identity service."""

from fastapi import HTTPException
from memoryhub_core.models.human_identity import HumanIdentity
from memoryhub_core.services.human_identity import HumanIdentityRefusedError
from memoryhub_core.services.human_identity import profile_for as core_profile_for
from sqlalchemy.ext.asyncio import AsyncSession

from src.identity import VerifiedIdentity


async def profile_for(
    db: AsyncSession, tenant_id: str, identity: VerifiedIdentity, *, refresh: bool,
) -> HumanIdentity:
    try:
        return await core_profile_for(
            db, tenant_id,
            issuer=identity.issuer,
            subject=identity.subject,
            username=identity.username,
            display_name=identity.display_name,
            refresh=refresh,
        )
    except HumanIdentityRefusedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
