"""Queries behind human search grants and the per-row recheck.

``readable`` rechecks every returned row against the human policy before
content leaves Core, so a search never returns a memory the person cannot read.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.campaign import Campaign, CampaignMembership
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.queries.memories import memory_rows


async def project_campaigns(db: AsyncSession, tenant: str, project: str) -> set[str]:
    """Active campaigns a project is enrolled in, as the string ids campaign memories carry."""
    rows = (await db.execute(
        select(Campaign.id)
        .join(CampaignMembership, Campaign.id == CampaignMembership.campaign_id)
        .where(CampaignMembership.project_id == project, Campaign.tenant_id == tenant, Campaign.status == "active")
    )).scalars().all()
    return {str(row) for row in rows}


async def readable(db: AsyncSession, access: Access, ids) -> dict:
    """Rows among ``ids`` whose content the caller may see, rechecked in SQL and in policy."""
    ids = list(ids)
    if not ids:
        return {}
    rows = await memory_rows(db, ids, access.principal.tenant_id, access=access, content=True)
    return {row.id: row for row in rows if access.can_see_content(row)}


async def keyword_rows(db: AsyncSession, query: str, filters, limit: int):
    """Rank full-text matches using the shared memory search predicates."""
    tsquery = func.plainto_tsquery("english", query)
    rank = func.ts_rank(MemoryNode.search_vector, tsquery)
    result = await db.execute(
        select(MemoryNode, rank.label("kw_rank"))
        .where(*filters, MemoryNode.search_vector.op("@@")(tsquery))
        .order_by(rank.desc(), MemoryNode.id)
        .limit(limit)
    )
    return result.all()


async def keyword_count(db: AsyncSession, query: str, filters) -> int:
    """Count full-text matches before the result cut, under the same filters."""
    tsquery = func.plainto_tsquery("english", query)
    result = await db.execute(
        select(func.count()).select_from(MemoryNode)
        .where(*filters, MemoryNode.search_vector.op("@@")(tsquery))
    )
    return result.scalar_one()
