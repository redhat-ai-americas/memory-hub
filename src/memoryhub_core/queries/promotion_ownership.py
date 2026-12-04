"""Current ownership check for a personal memory proposed for publication."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.agent_owner import AgentOwner
from memoryhub_core.models.memory import MemoryNode


async def requester_owns(db: AsyncSession, node: MemoryNode, requester: str) -> bool:
    if node.owner_id == requester:
        return True
    binding = (await db.execute(
        select(AgentOwner.client_id).where(
            AgentOwner.tenant_id == node.tenant_id,
            AgentOwner.client_id == node.owner_id,
            AgentOwner.owner == requester,
        ).with_for_update()
    )).scalar_one_or_none()
    return binding is not None
