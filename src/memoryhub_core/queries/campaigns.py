"""Campaign lookups for project enrollment views.

Campaign names and status are tenant-wide information. Enrolled project names
follow project visibility: people do not learn the names of invite-only
projects they are not members of.
"""

import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.campaign import Campaign, CampaignMembership
from memoryhub_core.models.project import Project


async def visible_campaigns(db: AsyncSession, access: Access):
    stmt = select(Campaign).where(Campaign.tenant_id == access.principal.tenant_id)
    if access.principal.role != "admin":
        enrolled = [uuid.UUID(value) for value in access.human_campaigns]
        stmt = stmt.where(or_(Campaign.status == "active", Campaign.id.in_(enrolled)))
    return (await db.execute(stmt.order_by(Campaign.name))).scalars().all()


async def campaign_row(db: AsyncSession, access: Access, campaign_id: uuid.UUID, *, lock=False):
    return await campaign_for_tenant(db, access.principal.tenant_id, campaign_id, lock=lock)


async def campaign_for_tenant(db: AsyncSession, tenant_id: str, campaign_id: uuid.UUID, *, lock=False):
    stmt = select(Campaign).where(Campaign.id == campaign_id, Campaign.tenant_id == tenant_id)
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def enrollment(db: AsyncSession, campaign_id: uuid.UUID, project: str, *, lock=False):
    stmt = select(CampaignMembership).where(
        CampaignMembership.campaign_id == campaign_id, CampaignMembership.project_id == project,
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def enrolled_projects(db: AsyncSession, access: Access, campaign_ids: list[uuid.UUID]):
    if not campaign_ids:
        return {}
    stmt = (
        select(CampaignMembership.campaign_id, Project.name)
        .join(Project, Project.name == CampaignMembership.project_id)
        .where(Project.tenant_id == access.principal.tenant_id, CampaignMembership.campaign_id.in_(campaign_ids))
        .order_by(Project.name)
    )
    if access.principal.role != "admin":
        stmt = stmt.where(or_(Project.invite_only.is_(False), Project.name.in_(sorted(access.human_projects))))
    result = {campaign_id: [] for campaign_id in campaign_ids}
    for campaign_id, name in (await db.execute(stmt)).all():
        result[campaign_id].append(name)
    return result
