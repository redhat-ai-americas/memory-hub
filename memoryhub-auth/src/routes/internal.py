import hashlib
import logging
import os
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import get_session
from src.queries import active_client_for_key
from src.routes.token import _require_responsible_person
from src.schemas import ValidateApiKeyRequest, ValidateApiKeyResponse
from src.tenant_policy import client_policy

log = logging.getLogger("memoryhub-auth.routes.internal")

router = APIRouter(prefix="/internal", tags=["internal"])


async def require_service_key(
    x_service_key: str | None = Header(default=None),
) -> None:
    service_key = os.environ.get("AUTH_INTERNAL_SERVICE_KEY", "")
    if not service_key or not x_service_key or x_service_key != service_key:
        raise HTTPException(status_code=401, detail="Invalid or missing service key")


@router.post(
    "/validate-api-key",
    dependencies=[Depends(require_service_key)],
)
async def validate_api_key(
    body: ValidateApiKeyRequest,
    session: AsyncSession = Depends(get_session),
) -> ValidateApiKeyResponse:
    key_hash = hashlib.sha256(body.api_key.encode()).hexdigest()
    now = datetime.now(UTC)
    found = await active_client_for_key(session, key_hash)
    if found is None:
        raise HTTPException(status_code=401, detail="Invalid API key")
    client, key = found
    # Both OAuth tokens and MCP API keys must recheck the human responsible
    # for a personal agent before a new session can be established.
    if not (await client_policy(session, client.tenant_id)).allows_keys():
        raise HTTPException(status_code=401, detail="Invalid API key")
    await _require_responsible_person(client, session)
    if key is not None:
        key.last_used_at = now
    client.last_used_at = now
    await session.commit()
    return ValidateApiKeyResponse(
        user_id=client.client_id,
        name=client.client_name,
        identity_type=client.identity_type,
        tenant_id=client.tenant_id,
        scopes=client.default_scopes,
    )
