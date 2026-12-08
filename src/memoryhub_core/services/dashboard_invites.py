"""Single-use invitations with audited state changes.

Core owns the invitation lifecycle. The HTTP adapter authenticates an SSO
identity and applies the external RBAC grant after a durable claim. PostgreSQL
and Kubernetes cannot share a transaction; a stale claim can be retried with
the same code, and the RBAC gateway must be idempotent.
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.dashboard_invite import DashboardInvite
from memoryhub_core.queries import dashboard_invites as invite_queries
from memoryhub_core.services.audit import stage_event

INVITE_DAYS = 7
CLAIM_RETRY_AFTER = timedelta(minutes=1)


class InviteUnavailableError(ValueError):
    """The code is invalid, expired, or addressed to another identity."""


class InviteBusyError(ValueError):
    """Another request is currently applying this invitation."""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create(db: AsyncSession, *, tenant_id: str, actor: str, target_username: str) -> tuple[DashboardInvite, str]:
    if (not target_username or target_username != target_username.strip()
            or len(target_username) > 255 or any(ord(c) < 32 or c == "/" for c in target_username)):
        raise ValueError("Invalid SSO username")
    token = secrets.token_urlsafe(32)
    row = DashboardInvite(
        id=uuid.uuid4(), tenant_id=tenant_id, target_username=target_username,
        token_hash=_hash(token), created_by=actor, expires_at=datetime.now(UTC) + timedelta(days=INVITE_DAYS),
        state="open",
    )
    db.add(row)
    stage_event(db, actor_id=actor, tenant_id=tenant_id, event_type="access.invitation_created",
                scope="session", owner_id=target_username, metadata={"invite_id": str(row.id)})
    await db.flush()
    return row, token


async def revoke(db: AsyncSession, *, tenant_id: str, actor: str, invite_id: uuid.UUID) -> DashboardInvite:
    row = await invite_queries.by_id(db, tenant_id, invite_id, lock=True)
    if row is None:
        raise InviteUnavailableError("Invitation not found")
    if row.state != "open":
        raise InviteUnavailableError("Invitation is no longer open")
    row.state = "revoked"
    stage_event(db, actor_id=actor, tenant_id=tenant_id, event_type="access.invitation_revoked",
                scope="session", owner_id=row.target_username, metadata={"invite_id": str(row.id)})
    await db.flush()
    return row


async def claim(db: AsyncSession, *, tenant_id: str, username: str, token: str) -> DashboardInvite:
    if len(token) > 128:
        raise InviteUnavailableError("Invitation unavailable")
    row = await invite_queries.by_token_hash(db, tenant_id, _hash(token), lock=True)
    now = datetime.now(UTC)
    if row is None or row.target_username != username or row.expires_at <= now or row.state in ("accepted", "revoked"):
        raise InviteUnavailableError("Invitation unavailable")
    if row.state == "claiming" and row.claimed_at and row.claimed_at > now - CLAIM_RETRY_AFTER:
        raise InviteBusyError("Invitation is being applied")
    row.state, row.claimed_at = "claiming", now
    stage_event(db, actor_id=username, tenant_id=tenant_id, event_type="access.invitation_claimed",
                scope="session", owner_id=username, metadata={"invite_id": str(row.id)})
    await db.flush()
    return row


async def finish(db: AsyncSession, *, tenant_id: str, username: str, invite_id: uuid.UUID,
                 claimed_at: datetime, granted: bool) -> DashboardInvite:
    row = await invite_queries.by_id(db, tenant_id, invite_id, lock=True)
    if (row is None or row.target_username != username or row.state != "claiming"
            or row.claimed_at != claimed_at):
        raise InviteUnavailableError("Invitation unavailable")
    row.state = "accepted" if granted else "open"
    if granted:
        row.accepted_at = datetime.now(UTC)
    stage_event(db, actor_id=username, tenant_id=tenant_id,
                event_type="access.invitation_accepted" if granted else "access.invitation_failed",
                scope="session", owner_id=username, metadata={"invite_id": str(row.id)})
    await db.flush()
    return row
