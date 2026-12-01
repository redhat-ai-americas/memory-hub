import hashlib
import logging
import os
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import bcrypt
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.database import get_session
from src.entitlements import EntitlementUnavailableError
from src.models import AgentOwnerBinding, ApiKey, HumanIdentity, KeyAuditEvent, OAuthClient, RefreshToken
from src.people import IdentityChanged, current_uid
from src.queries import active_client_for_key, service_keys_page
from src.routes.token import revoke_person_sessions, revoke_tokens
from src.schemas import (
    ApiKeyCreatedResponse,
    ApiKeyResponse,
    ApiKeyRotatedResponse,
    ClientCreatedResponse,
    ClientResponse,
    CreateApiKeyRequest,
    CreateClientRequest,
    EndSessionsRequest,
    EndSessionsResponse,
    RevokeApiKeyRequest,
    SecretRotatedResponse,
    ServiceKeyResponse,
    ServiceKeysPage,
    UpdateClientRequest,
    VerifyApiKeyRequest,
    VerifyApiKeyResponse,
)

log = logging.getLogger("memoryhub-auth.routes.admin")

router = APIRouter(prefix="/admin", tags=["admin"])

DEFAULT_API_KEY_LIFETIME_DAYS = 90


def _api_key_expiry(days: int | None) -> datetime:
    return datetime.now(UTC) + timedelta(days=days or DEFAULT_API_KEY_LIFETIME_DAYS)


async def require_admin_key(
    x_admin_key: str | None = Header(default=None),
) -> None:
    """Validate the admin API key from the X-Admin-Key header."""
    admin_key = os.environ.get("AUTH_ADMIN_KEY", "")
    if not admin_key or not x_admin_key or x_admin_key != admin_key:
        raise HTTPException(status_code=401, detail="Invalid or missing admin key")


def _client_to_response(client: OAuthClient, owner: str | None = None) -> ClientResponse:
    return ClientResponse(
        client_id=client.client_id,
        client_name=client.client_name,
        identity_type=client.identity_type,
        tenant_id=client.tenant_id,
        default_scopes=client.default_scopes,
        redirect_uris=client.redirect_uris,
        public=client.public,
        active=client.active,
        created_at=client.created_at,
        updated_at=client.updated_at,
        owner=owner,
        last_used_at=client.last_used_at,
    )


async def _owners(session: AsyncSession, clients: list[OAuthClient]) -> dict[tuple[str, str], str]:
    """The owner binding of each client, read in one query."""
    if not clients:
        return {}
    rows = await session.execute(select(AgentOwnerBinding).where(
        AgentOwnerBinding.client_id.in_([c.client_id for c in clients])))
    return {(b.tenant_id, b.client_id): b.owner for b in rows.scalars()}


async def _response(session: AsyncSession, client: OAuthClient) -> ClientResponse:
    owners = await _owners(session, [client])
    return _client_to_response(client, owners.get((client.tenant_id, client.client_id)))


def _with_owner_binding(stmt, owner: str | None):
    """Apply the dashboard owner check in the same DB query as the operation."""
    if owner is None:
        return stmt
    return stmt.join(
        AgentOwnerBinding,
        and_(
            AgentOwnerBinding.tenant_id == OAuthClient.tenant_id,
            AgentOwnerBinding.client_id == OAuthClient.client_id,
        ),
    ).where(AgentOwnerBinding.owner == owner)


@router.get("/clients", dependencies=[Depends(require_admin_key)])
async def list_clients(
    tenant_id: str | None = Query(default=None, description="Filter by tenant"),
    owner: str | None = Query(default=None, description="Filter by owner binding"),
    session: AsyncSession = Depends(get_session),
) -> list[ClientResponse]:
    stmt = _with_owner_binding(select(OAuthClient), owner)
    if tenant_id is not None:
        stmt = stmt.where(OAuthClient.tenant_id == tenant_id)
    result = await session.execute(stmt)
    clients = result.scalars().all()
    owners = await _owners(session, list(clients))
    return [_client_to_response(c, owners.get((c.tenant_id, c.client_id))) for c in clients]


@router.post(
    "/clients",
    status_code=201,
    dependencies=[Depends(require_admin_key)],
)
async def create_client(
    body: CreateClientRequest,
    session: AsyncSession = Depends(get_session),
) -> ClientCreatedResponse:
    # Check for duplicate client_id
    existing = await session.execute(
        select(OAuthClient).where(OAuthClient.client_id == body.client_id)
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Client with client_id '{body.client_id}' already exists",
        )

    plaintext_secret = secrets.token_urlsafe(32)
    secret_hash = bcrypt.hashpw(
        plaintext_secret.encode(), bcrypt.gensalt()
    ).decode()

    api_key = "mh-dev-" + secrets.token_hex(8)
    api_key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    api_key_expires_at = _api_key_expiry(body.api_key_lifetime_days)

    now = datetime.now(UTC)
    client = OAuthClient(
        client_id=body.client_id,
        client_secret_hash=secret_hash,
        client_name=body.client_name,
        identity_type=body.identity_type,
        tenant_id=body.tenant_id,
        default_scopes=body.default_scopes,
        redirect_uris=body.redirect_uris,
        public=body.public,
        active=True,
        created_at=now,
        updated_at=now,
        api_key_hash=api_key_hash,
        api_key_expires_at=api_key_expires_at,
    )
    session.add(client)
    if body.owner is not None:
        session.add(AgentOwnerBinding(
            tenant_id=body.tenant_id, client_id=body.client_id, owner=body.owner,
        ))
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Client or owner binding already exists") from exc
    await session.refresh(client)

    log.info("Created client %s (tenant=%s)", body.client_id, body.tenant_id)

    return ClientCreatedResponse(
        client_id=client.client_id,
        client_name=client.client_name,
        identity_type=client.identity_type,
        tenant_id=client.tenant_id,
        default_scopes=client.default_scopes,
        redirect_uris=client.redirect_uris,
        public=client.public,
        active=client.active,
        created_at=client.created_at,
        updated_at=client.updated_at,
        client_secret=plaintext_secret,
        api_key=api_key,
        api_key_expires_at=client.api_key_expires_at,
    )


@router.get("/clients/{client_id}", dependencies=[Depends(require_admin_key)])
async def get_client(
    client_id: str,
    tenant_id: str | None = Query(default=None, description="Filter by tenant"),
    owner: str | None = Query(default=None, description="Filter by owner binding"),
    session: AsyncSession = Depends(get_session),
) -> ClientResponse:
    stmt = _with_owner_binding(select(OAuthClient).where(OAuthClient.client_id == client_id), owner)
    if tenant_id is not None:
        stmt = stmt.where(OAuthClient.tenant_id == tenant_id)
    result = await session.execute(stmt)
    client = result.scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found")
    return await _response(session, client)


@router.patch("/clients/{client_id}", dependencies=[Depends(require_admin_key)])
async def update_client(
    client_id: str,
    body: UpdateClientRequest,
    tenant_id: str | None = Query(default=None, description="Filter by tenant"),
    owner: str | None = Query(default=None, description="Filter by owner binding"),
    session: AsyncSession = Depends(get_session),
) -> ClientResponse:
    stmt = _with_owner_binding(select(OAuthClient).where(OAuthClient.client_id == client_id), owner)
    if tenant_id is not None:
        stmt = stmt.where(OAuthClient.tenant_id == tenant_id)
    result = await session.execute(stmt)
    client = result.scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found")

    if body.client_name is not None:
        client.client_name = body.client_name
    if body.active is not None:
        client.active = body.active
    if body.default_scopes is not None:
        client.default_scopes = body.default_scopes
    if body.redirect_uris is not None:
        client.redirect_uris = body.redirect_uris
    if body.public is not None:
        client.public = body.public

    client.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(client)

    log.info("Updated client %s", client_id)
    return await _response(session, client)


@router.post(
    "/clients/{client_id}/rotate-secret",
    dependencies=[Depends(require_admin_key)],
)
async def rotate_secret(
    client_id: str,
    tenant_id: str | None = Query(default=None, description="Filter by tenant"),
    owner: str | None = Query(default=None, description="Filter by owner binding"),
    api_key_lifetime_days: int | None = Query(default=None, ge=1, le=3650),
    session: AsyncSession = Depends(get_session),
) -> SecretRotatedResponse:
    stmt = _with_owner_binding(select(OAuthClient).where(OAuthClient.client_id == client_id), owner)
    if tenant_id is not None:
        stmt = stmt.where(OAuthClient.tenant_id == tenant_id)
    result = await session.execute(stmt)
    client = result.scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found")

    plaintext_secret = secrets.token_urlsafe(32)
    client.client_secret_hash = bcrypt.hashpw(
        plaintext_secret.encode(), bcrypt.gensalt()
    ).decode()
    api_key = "mh-dev-" + secrets.token_hex(8)
    client.api_key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    client.api_key_expires_at = _api_key_expiry(api_key_lifetime_days)
    client.updated_at = datetime.now(UTC)
    await session.commit()

    log.info("Rotated secret and API key for client %s", client_id)
    return SecretRotatedResponse(
        client_id=client.client_id,
        client_secret=plaintext_secret,
        api_key=api_key,
        api_key_expires_at=client.api_key_expires_at,
    )


@router.post(
    "/clients/{client_id}/rotate-api-key",
    dependencies=[Depends(require_admin_key)],
)
async def rotate_api_key(
    client_id: str,
    tenant_id: str | None = Query(default=None, description="Filter by tenant"),
    owner: str | None = Query(default=None, description="Filter by owner binding"),
    api_key_lifetime_days: int | None = Query(default=None, ge=1, le=3650),
    session: AsyncSession = Depends(get_session),
) -> ApiKeyRotatedResponse:
    stmt = _with_owner_binding(select(OAuthClient).where(OAuthClient.client_id == client_id), owner)
    if tenant_id is not None:
        stmt = stmt.where(OAuthClient.tenant_id == tenant_id)
    result = await session.execute(stmt)
    client = result.scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found")

    api_key = "mh-dev-" + secrets.token_hex(8)
    client.api_key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    client.api_key_expires_at = _api_key_expiry(api_key_lifetime_days)
    client.updated_at = datetime.now(UTC)
    await session.commit()

    log.info("Rotated API key for client %s", client_id)
    return ApiKeyRotatedResponse(client_id=client.client_id, api_key=api_key,
                                 api_key_expires_at=client.api_key_expires_at)


# ---------------------------------------------------------------------------
# Stand-alone API keys
# ---------------------------------------------------------------------------

KEY_PREFIX = "mh-key-"


@router.get("/service-keys", dependencies=[Depends(require_admin_key)])
async def list_service_keys(
    tenant_id: str = Query(min_length=1),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> ServiceKeysPage:
    total, rows = await service_keys_page(session, tenant_id, limit=limit, offset=offset)
    return ServiceKeysPage(
        items=[ServiceKeyResponse(**_key_to_response(key).model_dump(),
                                  client_name=client.client_name, client_active=client.active)
               for key, client in rows],
        total=total, limit=limit, offset=offset,
    )


async def _scoped_client(session: AsyncSession, client_id: str, tenant_id: str | None, owner: str | None):
    stmt = _with_owner_binding(select(OAuthClient).where(OAuthClient.client_id == client_id), owner)
    if tenant_id is not None:
        stmt = stmt.where(OAuthClient.tenant_id == tenant_id)
    client = (await session.execute(stmt)).scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' not found")
    return client


def _key_to_response(key: ApiKey) -> ApiKeyResponse:
    return ApiKeyResponse(
        id=key.id, client_id=key.client_id, prefix=key.prefix, label=key.label, created_by=key.created_by,
        created_at=key.created_at, expires_at=key.expires_at, last_used_at=key.last_used_at,
        revoked_at=key.revoked_at, revoked_by=key.revoked_by,
    )


def _stage_key_audit(session: AsyncSession, *, key: ApiKey, client: OAuthClient,
                     event_type: str, actor_id: str) -> None:
    # This is the authoritative record: the key and event share one auth DB
    # transaction. The dashboard's Core activity event is a separate projection.
    session.add(KeyAuditEvent(
        id=str(uuid.uuid4()), tenant_id=client.tenant_id, client_id=client.client_id,
        key_id=key.id, event_type=event_type, actor_id=actor_id, prefix=key.prefix,
        created_at=datetime.now(UTC),
    ))


@router.get("/clients/{client_id}/keys", dependencies=[Depends(require_admin_key)])
async def list_api_keys(
    client_id: str,
    tenant_id: str | None = Query(default=None, description="Filter by tenant"),
    owner: str | None = Query(default=None, description="Filter by owner binding"),
    session: AsyncSession = Depends(get_session),
) -> list[ApiKeyResponse]:
    client = await _scoped_client(session, client_id, tenant_id, owner)
    keys = (await session.execute(
        select(ApiKey).where(ApiKey.client_id == client.client_id).order_by(ApiKey.created_at.desc())
    )).scalars().all()
    return [_key_to_response(k) for k in keys]


@router.post("/clients/{client_id}/keys", status_code=201, dependencies=[Depends(require_admin_key)])
async def create_api_key(
    client_id: str,
    body: CreateApiKeyRequest,
    tenant_id: str | None = Query(default=None, description="Filter by tenant"),
    owner: str | None = Query(default=None, description="Filter by owner binding"),
    session: AsyncSession = Depends(get_session),
) -> ApiKeyCreatedResponse:
    client = await _scoped_client(session, client_id, tenant_id, owner)
    plaintext = KEY_PREFIX + secrets.token_urlsafe(24)
    now = datetime.now(UTC)
    key = ApiKey(
        id=str(uuid.uuid4()), client_id=client.client_id, tenant_id=client.tenant_id,
        key_hash=hashlib.sha256(plaintext.encode()).hexdigest(), prefix=plaintext[:12], label=body.label,
        created_by=body.created_by, created_at=now,
        expires_at=now + timedelta(days=body.expires_in_days) if body.expires_in_days else None,
    )
    session.add(key)
    _stage_key_audit(session, key=key, client=client, event_type="identity.key_issued",
                     actor_id=body.created_by)
    try:
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    log.info("Issued API key %s for client %s", key.prefix, client.client_id)
    return ApiKeyCreatedResponse(**_key_to_response(key).model_dump(), api_key=plaintext)


@router.post("/clients/{client_id}/keys/{key_id}/revoke", dependencies=[Depends(require_admin_key)])
async def revoke_api_key(
    client_id: str,
    key_id: str,
    body: RevokeApiKeyRequest,
    tenant_id: str | None = Query(default=None, description="Filter by tenant"),
    owner: str | None = Query(default=None, description="Filter by owner binding"),
    session: AsyncSession = Depends(get_session),
) -> ApiKeyResponse:
    client = await _scoped_client(session, client_id, tenant_id, owner)
    key = (await session.execute(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.client_id == client.client_id).with_for_update()
    )).scalar_one_or_none()
    if key is None:
        raise HTTPException(status_code=404, detail="API key not found")
    if key.revoked_at is None:
        key.revoked_at = datetime.now(UTC)
        key.revoked_by = body.revoked_by
        _stage_key_audit(session, key=key, client=client, event_type="identity.key_revoked",
                         actor_id=body.revoked_by)
        try:
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        log.info("Revoked API key %s of client %s", key.prefix, client.client_id)
    return _key_to_response(key)


@router.post("/verify-api-key", dependencies=[Depends(require_admin_key)])
async def verify_api_key(
    body: VerifyApiKeyRequest, session: AsyncSession = Depends(get_session),
) -> VerifyApiKeyResponse:
    """Which active client in the tenant this key belongs to: proof of holding the client's credentials.

    Used to link an existing agent to the person who holds its key. It does
    not count as a use of the key.
    """
    found = await active_client_for_key(session, hashlib.sha256(body.api_key.encode()).hexdigest(),
                                        tenant_id=body.tenant_id)
    if found is None:
        raise HTTPException(status_code=404, detail="No active client in this tenant holds that key")
    client, _key = found
    return VerifyApiKeyResponse(client_id=client.client_id, identity_type=client.identity_type)
# --- People: explicit end of sessions and blocking (#744) -------------------


@router.post("/people/{username}/end-sessions", response_model=EndSessionsResponse,
             dependencies=[Depends(require_admin_key)])
async def end_sessions(username: str, body: EndSessionsRequest,
                       session: AsyncSession = Depends(get_session)) -> EndSessionsResponse:
    """Revoke a person's refresh-token families; optionally their agents' and block them.

    Revocation is final: a new sign-in is required even if access is later
    restored. Access tokens already issued stay valid until they expire
    (AUTH_ACCESS_TOKEN_TTL).
    """
    sessions = await revoke_person_sessions(session, body.tenant_id, username)
    agents = 0
    if body.include_agents:
        owned = select(AgentOwnerBinding.client_id).where(
            AgentOwnerBinding.tenant_id == body.tenant_id, AgentOwnerBinding.owner == username)
        agents = await revoke_tokens(session, RefreshToken.client_id.in_(owned))
    profile = (await session.execute(select(HumanIdentity).where(
        HumanIdentity.tenant_id == body.tenant_id, HumanIdentity.username == username,
    ))).scalar_one_or_none()
    disabled = False
    if body.disable:
        if profile is None:
            # Never signed in: record a blocked profile for the current account.
            try:
                uid = await current_uid(username)
            except (IdentityChanged, EntitlementUnavailableError):
                uid = None
            if uid:
                profile = HumanIdentity(id=str(uuid.uuid4()), tenant_id=body.tenant_id,
                                        issuer=settings.verified_issuer(), subject=uid, username=username)
                session.add(profile)
        if profile is not None:
            profile.disabled_at = datetime.now(UTC)
            disabled = True
    await session.commit()
    log.warning("Sessions of %r ended by admin (%s): %d session token(s), %d agent token(s), disabled=%s",
                username, body.reason, sessions, agents, disabled)
    return EndSessionsResponse(username=username, sessions_revoked=sessions, agent_tokens_revoked=agents,
                               disabled=disabled, profile_found=profile is not None)


@router.post("/people/{username}/enable", dependencies=[Depends(require_admin_key)])
async def enable_person(username: str, tenant_id: str = Query(...),
                        session: AsyncSession = Depends(get_session)) -> dict:
    """Lift a block. Revoked sessions stay revoked: the person signs in again."""
    profile = (await session.execute(select(HumanIdentity).where(
        HumanIdentity.tenant_id == tenant_id, HumanIdentity.username == username,
    ))).scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=404, detail="No profile for this username")
    profile.disabled_at = None
    await session.commit()
    log.warning("Profile of %r re-enabled by admin", username)
    return {"username": username, "disabled": False}
