"""The single Core read boundary for invitations to a personal memory."""

from __future__ import annotations

import uuid

from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.agent_owner import AgentOwner
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.personal_sharing import PersonalPromotionInvitation, PersonalSharingPreference


def _still_owned():
    """The invited source must still belong to the inviting person or their agent."""
    return or_(
        MemoryNode.owner_id == PersonalPromotionInvitation.owner_id,
        exists(select(AgentOwner.client_id).where(
            AgentOwner.tenant_id == PersonalPromotionInvitation.tenant_id,
            AgentOwner.client_id == MemoryNode.owner_id,
            AgentOwner.owner == PersonalPromotionInvitation.owner_id,
        )),
    )


async def setting(db: AsyncSession, tenant: str, owner: str, *, lock: bool = False):
    stmt = select(PersonalSharingPreference).where(PersonalSharingPreference.tenant_id == tenant,
                                                   PersonalSharingPreference.owner_id == owner)
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def invitation(db: AsyncSession, tenant: str, memory_id: uuid.UUID, recipient: str, *, lock: bool = False):
    stmt = select(PersonalPromotionInvitation).where(
        PersonalPromotionInvitation.tenant_id == tenant,
        PersonalPromotionInvitation.memory_id == memory_id,
        PersonalPromotionInvitation.recipient_id == recipient,
        PersonalPromotionInvitation.revoked_at.is_(None),
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def invitation_for_owner(db: AsyncSession, tenant: str, invitation_id: uuid.UUID, owner: str,
                               *, lock: bool = False):
    stmt = select(PersonalPromotionInvitation).where(
        PersonalPromotionInvitation.id == invitation_id,
        PersonalPromotionInvitation.tenant_id == tenant,
        PersonalPromotionInvitation.owner_id == owner,
        PersonalPromotionInvitation.revoked_at.is_(None),
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def owner_invitations(db: AsyncSession, access: Access):
    """Invitations the owner created, for memories still theirs."""
    rows = await db.execute(
        select(PersonalPromotionInvitation, MemoryNode)
        .join(MemoryNode, MemoryNode.id == PersonalPromotionInvitation.memory_id)
        .where(PersonalPromotionInvitation.tenant_id == access.principal.tenant_id,
               PersonalPromotionInvitation.owner_id == access.principal.username,
               PersonalPromotionInvitation.revoked_at.is_(None),
               MemoryNode.tenant_id == access.principal.tenant_id,
               MemoryNode.scope == "user", MemoryNode.owner_id.in_(access.identities))
        .order_by(PersonalPromotionInvitation.created_at.desc())
    )
    return rows.all()


async def received_invitations(db: AsyncSession, access: Access):
    """Only named recipients may read the invited source through this path."""
    rows = await db.execute(
        select(PersonalPromotionInvitation, MemoryNode)
        .join(MemoryNode, MemoryNode.id == PersonalPromotionInvitation.memory_id)
        .join(PersonalSharingPreference,
              (PersonalSharingPreference.tenant_id == PersonalPromotionInvitation.tenant_id)
              & (PersonalSharingPreference.owner_id == PersonalPromotionInvitation.owner_id))
        .where(PersonalPromotionInvitation.tenant_id == access.principal.tenant_id,
               PersonalPromotionInvitation.recipient_id == access.principal.username,
               PersonalPromotionInvitation.revoked_at.is_(None), PersonalSharingPreference.enabled.is_(True),
               _still_owned(),
               MemoryNode.tenant_id == access.principal.tenant_id,
               MemoryNode.scope == "user", MemoryNode.status == "active",
               MemoryNode.deleted_at.is_(None), MemoryNode.is_current.is_(True))
        .order_by(PersonalPromotionInvitation.created_at.desc())
    )
    return rows.all()


async def invited_memory_ids(db: AsyncSession, access: Access, ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """Source IDs a recipient may still show in their own request history."""
    if not ids or access.principal.role != "user":
        return set()
    stmt = (
        select(MemoryNode.id)
        .join(PersonalPromotionInvitation, PersonalPromotionInvitation.memory_id == MemoryNode.id)
        .join(PersonalSharingPreference,
              (PersonalSharingPreference.tenant_id == PersonalPromotionInvitation.tenant_id)
              & (PersonalSharingPreference.owner_id == PersonalPromotionInvitation.owner_id))
        .where(MemoryNode.id.in_(ids), MemoryNode.tenant_id == access.principal.tenant_id,
               MemoryNode.scope == "user", MemoryNode.status == "active",
               MemoryNode.deleted_at.is_(None), MemoryNode.is_current.is_(True),
               PersonalPromotionInvitation.tenant_id == access.principal.tenant_id,
               PersonalPromotionInvitation.recipient_id == access.principal.username,
               PersonalPromotionInvitation.revoked_at.is_(None), PersonalSharingPreference.enabled.is_(True),
               _still_owned())
    )
    return set((await db.execute(stmt)).scalars())


async def current_owner(db: AsyncSession, node: MemoryNode) -> str:
    """Resolve an agent-owned personal memory to the current human owner."""
    owner = (await db.execute(select(AgentOwner.owner).where(
        AgentOwner.tenant_id == node.tenant_id, AgentOwner.client_id == node.owner_id,
    ))).scalar_one_or_none()
    return owner or node.owner_id


async def consenting_owner(db: AsyncSession, node: MemoryNode, proposer: str, *, lock: bool = False) -> str | None:
    """Owner or invited person; the owner may revoke before Admin approval."""
    owner = await current_owner(db, node)
    if proposer == owner:
        return owner
    setting_row = await setting(db, node.tenant_id, owner, lock=lock)
    if setting_row is None or not setting_row.enabled:
        return None
    invited = await invitation(db, node.tenant_id, node.id, proposer, lock=lock)
    return owner if invited is not None and invited.owner_id == owner else None
