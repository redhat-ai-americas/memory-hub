"""Owner-controlled, audited grants to propose publishing one private memory.

The grant is limited to one named person and one memory. It never changes the
normal memory visibility policy: only the dedicated invitation read can show
the source to the recipient. Disabling sharing suspends every grant immediately.
Callers commit the grant and its audit event together.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.personal_sharing import PersonalPromotionInvitation, PersonalSharingPreference
from memoryhub_core.queries import memories as memory_queries
from memoryhub_core.queries import personal_sharing as sharing_queries
from memoryhub_core.services.audit import stage_event


class SharingForbiddenError(PermissionError):
    """The caller cannot create or change this private grant."""


class SharingNotFoundError(LookupError):
    """The memory or invitation is not visible to the caller."""


class SharingValidationError(ValueError):
    """The invitation does not name an eligible recipient."""


def _person(access: Access) -> None:
    if access.principal.role != "user":
        raise SharingForbiddenError("Personal sharing belongs to people")


def _audit(db, access: Access, event_type: str, *, memory_id=None, **metadata) -> None:
    stage_event(db, actor_id=access.principal.username, tenant_id=access.principal.tenant_id,
                event_type=event_type, scope="user", owner_id=access.principal.username,
                memory_id=memory_id, metadata=metadata)


async def sharing_enabled(db: AsyncSession, access: Access) -> bool:
    _person(access)
    row = await sharing_queries.setting(db, access.principal.tenant_id, access.principal.username)
    return bool(row and row.enabled)


async def set_sharing_enabled(db: AsyncSession, access: Access, enabled: bool) -> bool:
    _person(access)
    tenant, owner = access.principal.tenant_id, access.principal.username
    await db.execute(insert(PersonalSharingPreference).values(
        tenant_id=tenant, owner_id=owner, enabled=False,
    ).on_conflict_do_nothing(index_elements=["tenant_id", "owner_id"]))
    row = await sharing_queries.setting(db, tenant, owner, lock=True)
    if row.enabled != enabled:
        row.enabled = enabled
        await db.flush()
        _audit(db, access, "sharing.preference_changed", enabled=enabled)
    return row.enabled


async def invite_to_propose(db: AsyncSession, access: Access, memory_id: uuid.UUID,
                            recipient: str) -> PersonalPromotionInvitation:
    _person(access)
    recipient = recipient.strip()
    if not recipient or len(recipient) > 255 or recipient in access.identities:
        raise SharingValidationError("Choose another person by their sign-in name")
    if not await sharing_enabled(db, access):
        raise SharingForbiddenError("Enable personal promotion invitations first")
    node = await memory_queries.get_memory_row(db, memory_id, access.principal.tenant_id, live=True)
    if (node is None or node.scope != "user" or node.owner_id not in access.identities
            or node.status != "active" or not node.is_current):
        raise SharingNotFoundError("Personal memory not found")
    existing = await sharing_queries.invitation(db, access.principal.tenant_id, memory_id, recipient)
    if existing is not None:
        return existing
    invite_id = uuid.uuid4()
    inserted = await db.execute(insert(PersonalPromotionInvitation).values(
        id=invite_id, tenant_id=access.principal.tenant_id, memory_id=memory_id,
        owner_id=access.principal.username, recipient_id=recipient,
    ).on_conflict_do_nothing(index_elements=["tenant_id", "memory_id", "recipient_id"],
                             index_where=PersonalPromotionInvitation.revoked_at.is_(None)).returning(
        PersonalPromotionInvitation.id))
    if inserted.scalar_one_or_none() is None:
        return await sharing_queries.invitation(db, access.principal.tenant_id, memory_id, recipient)
    _audit(db, access, "sharing.invited", memory_id=memory_id, recipient_id=recipient)
    return await sharing_queries.invitation(db, access.principal.tenant_id, memory_id, recipient)


async def revoke_invitation(db: AsyncSession, access: Access, invitation_id: uuid.UUID) -> None:
    _person(access)
    invite = await sharing_queries.invitation_for_owner(
        db, access.principal.tenant_id, invitation_id, access.principal.username, lock=True,
    )
    if invite is None:
        raise SharingNotFoundError("Invitation not found")
    invite.revoked_at = datetime.now(UTC)
    await db.flush()
    _audit(db, access, "sharing.revoked", memory_id=invite.memory_id, recipient_id=invite.recipient_id)
