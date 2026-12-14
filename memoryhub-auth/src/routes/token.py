import base64
import hashlib
import logging
from datetime import UTC, datetime, timedelta

import bcrypt
from fastapi import APIRouter, Depends, Form
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.database import get_session
from src.errors import OAuthError
from src.models import AgentOwnerBinding, AuthSession, OAuthClient, RefreshToken
from src.token_exchange import (
    lookup_exchange_client,
    parse_service_account,
    resolve_tenant,
    validate_subject_token,
)
from src.tokens import create_access_token, create_refresh_token

log = logging.getLogger("memoryhub-auth.routes.token")

router = APIRouter()


async def _owner_of(client: OAuthClient, session: AsyncSession) -> str | None:
    """Return the verified human owner bound to this user agent, if any."""
    if client.identity_type != "user":
        return None
    result = await session.execute(select(AgentOwnerBinding.owner).where(
        AgentOwnerBinding.tenant_id == client.tenant_id,
        AgentOwnerBinding.client_id == client.client_id,
    ))
    return result.scalar_one_or_none()


async def _owner_agent_ids(
    session: AsyncSession, tenant_id: str, owner: str | None,
) -> list[str]:
    """Return all user agents bound to a person in this tenant."""
    if not owner:
        return []
    result = await session.execute(
        select(AgentOwnerBinding.client_id)
        .where(
            AgentOwnerBinding.tenant_id == tenant_id,
            AgentOwnerBinding.owner == owner,
        )
        .order_by(AgentOwnerBinding.client_id)
    )
    return list(result.scalars().all())


async def _owner_access_for(
    client: OAuthClient, session: AsyncSession,
) -> tuple[str | None, list[str]]:
    """Return a personal agent's owner and all of that owner's agent IDs."""
    owner = await _owner_of(client, session)
    return owner, await _owner_agent_ids(session, client.tenant_id, owner)


async def _authenticate_client(
    client_id: str, client_secret: str, session: AsyncSession
) -> OAuthClient:
    """Validate client credentials against the database."""
    result = await session.execute(
        select(OAuthClient).where(
            OAuthClient.client_id == client_id,
            OAuthClient.active == True,  # noqa: E712
        )
    )
    client = result.scalar_one_or_none()
    if client is None:
        raise OAuthError(401, "invalid_client", "Unknown or inactive client")

    if not bcrypt.checkpw(client_secret.encode(), client.client_secret_hash.encode()):
        raise OAuthError(401, "invalid_client", "Invalid client secret")

    # Saved with the token the handler commits; a failed grant commits nothing.
    client.last_used_at = datetime.now(UTC)
    return client


async def _lookup_client(client_id: str, session: AsyncSession) -> OAuthClient:
    """Look up an active client without secret validation (for public clients)."""
    result = await session.execute(
        select(OAuthClient).where(
            OAuthClient.client_id == client_id,
            OAuthClient.active == True,  # noqa: E712
        )
    )
    client = result.scalar_one_or_none()
    if client is None:
        raise OAuthError(401, "invalid_client", "Unknown or inactive client")
    client.last_used_at = datetime.now(UTC)
    return client


def _verify_pkce(code_verifier: str, code_challenge: str) -> bool:
    """Verify PKCE S256: base64url(SHA256(verifier)) == challenge."""
    try:
        digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    except UnicodeEncodeError:
        return False  # RFC 7636 §4.1: verifier is unreserved ASCII only
    computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return computed == code_challenge


def _resolve_scopes(requested: str | None, client: OAuthClient) -> list[str]:
    """Resolve requested scopes against client's allowed scopes."""
    allowed = set(client.default_scopes)
    if not requested:
        return sorted(allowed)
    requested_set = set(requested.split())
    invalid = requested_set - allowed
    if invalid:
        raise OAuthError(
            400,
            "invalid_scope",
            f"Client not authorized for scopes: {' '.join(sorted(invalid))}",
        )
    return sorted(requested_set)


@router.post("/token")
async def token_endpoint(
    grant_type: str = Form(...),
    client_id: str = Form(default=None),
    client_secret: str = Form(default=None),
    scope: str = Form(default=None),
    refresh_token: str = Form(default=None),
    code: str = Form(default=None),
    redirect_uri: str = Form(default=None),
    code_verifier: str = Form(default=None),
    subject_token: str = Form(default=None),
    subject_token_type: str = Form(default=None),
    session: AsyncSession = Depends(get_session),
):
    """OAuth 2.1 token endpoint."""

    if grant_type == "client_credentials":
        return await _handle_client_credentials(
            client_id, client_secret, scope, session
        )
    elif grant_type == "refresh_token":
        return await _handle_refresh_token(
            client_id, client_secret, refresh_token, session
        )
    elif grant_type == "authorization_code":
        return await _handle_authorization_code(
            client_id, client_secret, code, redirect_uri, code_verifier, session
        )
    elif grant_type == "urn:ietf:params:oauth:grant-type:token-exchange":
        return await _handle_token_exchange(
            client_id, subject_token, subject_token_type, scope, session
        )
    else:
        raise OAuthError(
            400,
            "unsupported_grant_type",
            f"Grant type '{grant_type}' is not supported. "
            "Supported: client_credentials, refresh_token, "
            "authorization_code, urn:ietf:params:oauth:grant-type:token-exchange",
        )


async def _handle_client_credentials(
    client_id: str | None,
    client_secret: str | None,
    scope: str | None,
    session: AsyncSession,
) -> dict:
    if not client_id or not client_secret:
        raise OAuthError(
            400, "invalid_request", "client_id and client_secret are required"
        )

    client = await _authenticate_client(client_id, client_secret, session)
    scopes = _resolve_scopes(scope, client)
    owner_id, owner_agent_ids = await _owner_access_for(client, session)

    access_token = create_access_token(
        subject=client.client_id,
        identity_type=client.identity_type,
        tenant_id=client.tenant_id,
        scopes=scopes,
        owner_id=owner_id,
        owner_agent_ids=owner_agent_ids,
    )

    raw_refresh, refresh_hash = create_refresh_token()
    rt = RefreshToken(
        token_hash=refresh_hash,
        client_id=client.client_id,
        subject=client.client_id,
        scopes=scopes,
        tenant_id=client.tenant_id,
        expires_at=datetime.now(UTC)
        + timedelta(seconds=settings.refresh_token_ttl),
    )
    session.add(rt)
    await session.commit()

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_ttl,
        "refresh_token": raw_refresh,
        "scope": " ".join(scopes),
    }


async def _handle_refresh_token(
    client_id: str | None,
    client_secret: str | None,
    refresh_token: str | None,
    session: AsyncSession,
) -> dict:
    if not client_id:
        raise OAuthError(400, "invalid_request", "client_id is required for refresh_token grant")
    if not refresh_token:
        raise OAuthError(400, "invalid_request", "refresh_token is required")

    # Public clients: skip secret validation, rely on refresh token binding.
    # Confidential clients: require client_secret.
    client = await _lookup_client(client_id, session)
    if not client.public:
        if not client_secret:
            raise OAuthError(
                400, "invalid_request", "client_secret is required for confidential clients"
            )
        if not bcrypt.checkpw(client_secret.encode(), client.client_secret_hash.encode()):
            raise OAuthError(401, "invalid_client", "Invalid client secret")

    token_hash = hashlib.sha256(refresh_token.encode()).hexdigest()
    result = await session.execute(
        select(RefreshToken).where(
            RefreshToken.token_hash == token_hash,
            RefreshToken.revoked == False,  # noqa: E712
            RefreshToken.expires_at > datetime.now(UTC),
        )
    )
    stored_rt = result.scalar_one_or_none()
    if stored_rt is None:
        raise OAuthError(
            401, "invalid_grant", "Invalid, expired, or revoked refresh token"
        )

    # Verify the refresh token belongs to the authenticated client
    if stored_rt.client_id != client.client_id:
        raise OAuthError(401, "invalid_grant", "Refresh token does not belong to this client")

    # Revoke old token, issue new pair — single transaction
    stored_rt.revoked = True
    stored_rt.revoked_at = datetime.now(UTC)

    scopes = stored_rt.scopes
    owner_id = None
    owner_agent_ids = []
    if client.identity_type == "user":
        owner_id = await _owner_of(client, session)
        owner_agent_ids = await _owner_agent_ids(
            session, stored_rt.tenant_id, owner_id or stored_rt.subject,
        )
    access_token = create_access_token(
        subject=stored_rt.subject,
        identity_type=client.identity_type,
        tenant_id=stored_rt.tenant_id,
        scopes=scopes,
        owner_id=owner_id,
        owner_agent_ids=owner_agent_ids,
    )

    raw_refresh_new, refresh_hash_new = create_refresh_token()
    new_rt = RefreshToken(
        token_hash=refresh_hash_new,
        client_id=client.client_id,
        subject=stored_rt.subject,
        scopes=scopes,
        tenant_id=stored_rt.tenant_id,
        expires_at=datetime.now(UTC)
        + timedelta(seconds=settings.refresh_token_ttl),
    )
    session.add(new_rt)
    await session.commit()

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_ttl,
        "refresh_token": raw_refresh_new,
        "scope": " ".join(scopes),
    }


async def _handle_authorization_code(
    client_id: str | None,
    client_secret: str | None,
    code: str | None,
    redirect_uri: str | None,
    code_verifier: str | None,
    session: AsyncSession,
) -> dict:
    if not client_id:
        raise OAuthError(400, "invalid_request", "client_id is required")
    if not code:
        raise OAuthError(400, "invalid_request", "code is required")
    if not redirect_uri:
        raise OAuthError(400, "invalid_request", "redirect_uri is required")
    if not code_verifier:
        raise OAuthError(400, "invalid_request", "code_verifier is required")

    # Authenticate client — public clients skip secret validation
    client = await _lookup_client(client_id, session)
    if not client.public:
        if not client_secret:
            raise OAuthError(
                400, "invalid_request", "client_secret is required for confidential clients"
            )
        if not bcrypt.checkpw(client_secret.encode(), client.client_secret_hash.encode()):
            raise OAuthError(401, "invalid_client", "Invalid client secret")

    # Atomically claim the authorization code — prevents TOCTOU replay.
    # UPDATE ... WHERE status='ready' returns the row only if we won the race.
    code_hash = hashlib.sha256(code.encode()).hexdigest()
    now = datetime.now(UTC)
    result = await session.execute(
        update(AuthSession)
        .where(
            AuthSession.code_hash == code_hash,
            AuthSession.status == "ready",
        )
        .values(status="used", used_at=now)
        .returning(AuthSession)
    )
    auth_session = result.scalar_one_or_none()
    if auth_session is None:
        raise OAuthError(400, "invalid_grant", "Invalid or expired authorization code")

    # Check expiry (naive-safe for SQLite tests)
    expires = auth_session.expires_at.replace(tzinfo=None)
    if expires < datetime.utcnow():
        raise OAuthError(400, "invalid_grant", "Authorization code has expired")

    # Verify client_id matches
    if auth_session.client_id != client_id:
        raise OAuthError(400, "invalid_grant", "client_id mismatch")

    # Verify redirect_uri matches
    if auth_session.client_redirect_uri != redirect_uri:
        raise OAuthError(400, "invalid_grant", "redirect_uri mismatch")

    # PKCE verification
    if not _verify_pkce(code_verifier, auth_session.code_challenge):
        raise OAuthError(400, "invalid_grant", "PKCE code_verifier mismatch")

    scopes = auth_session.scopes or []
    owner_agent_ids = await _owner_agent_ids(
        session, auth_session.tenant_id,
        auth_session.subject if auth_session.identity_type == "user" else None,
    )
    access_token = create_access_token(
        subject=auth_session.subject,
        identity_type=auth_session.identity_type,
        tenant_id=auth_session.tenant_id,
        scopes=scopes,
        owner_agent_ids=owner_agent_ids,
    )

    raw_refresh, refresh_hash = create_refresh_token()
    rt = RefreshToken(
        token_hash=refresh_hash,
        client_id=client_id,
        subject=auth_session.subject,
        scopes=scopes,
        tenant_id=auth_session.tenant_id,
        expires_at=datetime.now(UTC)
        + timedelta(seconds=settings.refresh_token_ttl),
    )
    session.add(rt)
    await session.commit()

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_ttl,
        "refresh_token": raw_refresh,
        "scope": " ".join(scopes),
    }


async def _handle_token_exchange(
    client_id: str | None,
    subject_token: str | None,
    subject_token_type: str | None,
    scope: str | None,
    session: AsyncSession,
) -> dict:
    if not settings.token_exchange_enabled:
        raise OAuthError(
            400,
            "unsupported_grant_type",
            "Token exchange is not enabled in this deployment",
        )
    if not client_id:
        raise OAuthError(400, "invalid_request", "client_id is required")
    if not subject_token:
        raise OAuthError(400, "invalid_request", "subject_token is required")

    if subject_token_type and subject_token_type != "urn:ietf:params:oauth:token-type:jwt":
        raise OAuthError(
            400,
            "invalid_request",
            f"Unsupported subject_token_type: {subject_token_type}",
        )

    token_info = await validate_subject_token(subject_token)
    namespace, sa_name = parse_service_account(token_info["username"])
    tenant_id = await resolve_tenant(namespace)

    client = await lookup_exchange_client(client_id, session)
    scopes = _resolve_scopes(scope, client)
    owner_id, owner_agent_ids = await _owner_access_for(client, session)

    subject = token_info["username"]
    access_token = create_access_token(
        subject=subject,
        identity_type=client.identity_type,
        tenant_id=tenant_id,
        scopes=scopes,
        owner_id=owner_id,
        owner_agent_ids=owner_agent_ids,
    )

    log.info(
        "Token exchange: sa=%s namespace=%s tenant=%s client=%s",
        sa_name, namespace, tenant_id, client_id,
    )

    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": settings.access_token_ttl,
        "issued_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "scope": " ".join(scopes),
    }
