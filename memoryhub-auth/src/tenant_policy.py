"""Auth enforcement of the tenant client policy stored by Core.

The persisted document has one owner, ``memoryhub_core.services.user_prefs``.
Auth reads only the quotas it needs when issuing or validating credentials.
"""

from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.policy import CLIENT_POLICY_DEFAULTS, client_policy_values
from src.models import TenantSettingsDocument

READ_SCOPES = {"memory:read", "memory:read:user", "memory:read:project",
               "memory:read:campaign", "memory:read:role", "memory:read:organizational",
               "memory:read:enterprise"}


def validate_client_scopes(scopes: list[str], identity_type: str) -> None:
    allowed = (READ_SCOPES | {"memory:write:user", "memory:write:project"}) if identity_type == "user" else (
        READ_SCOPES - {"memory:read", "memory:read:user"}
    )
    if not scopes or len(scopes) != len(set(scopes)) or set(scopes) - allowed:
        raise HTTPException(status_code=422, detail="Scopes are not allowed for this identity type")


@dataclass(frozen=True)
class ClientPolicy:
    connection_methods: str = CLIENT_POLICY_DEFAULTS["connection_methods"]
    key_lifetime_days: int = CLIENT_POLICY_DEFAULTS["key_lifetime_days"]
    key_lifetime_max_days: int = CLIENT_POLICY_DEFAULTS["key_lifetime_max_days"]

    def allows_keys(self) -> bool:
        return self.connection_methods != "oauth"

    def allows_oauth(self) -> bool:
        return self.connection_methods != "keys"

    def key_days(self, requested: int | None) -> int:
        days = requested or self.key_lifetime_days
        if not 1 <= days <= self.key_lifetime_max_days:
            raise HTTPException(status_code=422, detail="API key lifetime exceeds tenant policy")
        return days


async def client_policy(session: AsyncSession, tenant_id: str) -> ClientPolicy:
    row = (await session.execute(select(TenantSettingsDocument.values).where(
        TenantSettingsDocument.tenant_id == tenant_id,
    ))).scalar_one_or_none()
    return ClientPolicy(**client_policy_values(row))
