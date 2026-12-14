"""Account controls that are independent of transport and RBAC grants."""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.queries.human_identity import locked_profile
from memoryhub_core.services.audit import stage_event


class AccountNotFoundError(ValueError):
    """The account is not registered in this tenant."""


class AccountSelfChangeError(ValueError):
    """An administrator cannot disable their own account."""


async def set_account_disabled(
    db: AsyncSession, *, tenant_id: str, profile_id: str, actor: str, disabled: bool,
) -> None:
    """Lock, change and audit a verified human profile in one transaction."""
    try:
        profile = await locked_profile(db, tenant_id, profile_id)
        if profile is None:
            raise AccountNotFoundError("Account not found")
        if profile.username == actor:
            raise AccountSelfChangeError("An administrator cannot change their own account status")
        if (profile.disabled_at is not None) == disabled:
            return
        profile.disabled_at = datetime.now(UTC) if disabled else None
        stage_event(
            db, actor_id=actor, tenant_id=tenant_id,
            event_type="account.suspended" if disabled else "account.resumed",
            scope="session", owner_id=profile.username,
            metadata={"profile_id": profile_id},
        )
        await db.flush()
        await db.commit()
    except Exception:
        await db.rollback()
        raise
