"""Team lookups and summaries shared by Core clients.

People see teams they belong to and teams anyone may join; administrators see
every team in the tenant. Team rosters list people, never their activity.
"""

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.project import Project
from memoryhub_core.models.team import Team, TeamMembership, TeamProject


def _mine(access: Access):
    return select(TeamMembership.team_id).where(TeamMembership.user_id == access.principal.username)


def visible_team_clause(access: Access):
    tenant = Team.tenant_id == access.principal.tenant_id
    if access.principal.role == "admin":
        return tenant
    return tenant & or_(Team.invite_only.is_(False), Team.id.in_(_mine(access)))


async def visible_teams(db: AsyncSession, access: Access, *, mine=False):
    stmt = select(Team).where(visible_team_clause(access))
    if mine:
        stmt = stmt.where(Team.id.in_(_mine(access)))
    return (await db.execute(stmt.order_by(Team.name))).scalars().all()


async def team_row(db: AsyncSession, access: Access, team_id: uuid.UUID, *, lock=False, visible=True):
    stmt = select(Team).where(Team.id == team_id, Team.tenant_id == access.principal.tenant_id)
    if visible:
        stmt = stmt.where(visible_team_clause(access))
    if lock:
        stmt = stmt.with_for_update(of=Team)
    return (await db.execute(stmt)).scalar_one_or_none()


async def team_membership(db: AsyncSession, team_id: uuid.UUID, user_id: str, *, lock=False):
    stmt = select(TeamMembership).where(TeamMembership.team_id == team_id, TeamMembership.user_id == user_id)
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def team_members(db: AsyncSession, team_id: uuid.UUID):
    return (await db.execute(
        select(TeamMembership).where(TeamMembership.team_id == team_id)
        .order_by(TeamMembership.role, TeamMembership.user_id)
    )).scalars().all()


async def lead_count(db: AsyncSession, team_id: uuid.UUID) -> int:
    return (await db.execute(
        select(func.count()).select_from(TeamMembership)
        .where(TeamMembership.team_id == team_id, TeamMembership.role == "lead")
    )).scalar_one()


async def team_summaries(db: AsyncSession, access: Access, teams: list[Team]):
    """Member counts, the caller's role and linked projects for a batch of teams."""
    ids = [team.id for team in teams]
    if not ids:
        return {}
    counts = dict((await db.execute(
        select(TeamMembership.team_id, func.count()).where(TeamMembership.team_id.in_(ids))
        .group_by(TeamMembership.team_id)
    )).all())
    roles = dict((await db.execute(
        select(TeamMembership.team_id, TeamMembership.role)
        .where(TeamMembership.team_id.in_(ids), TeamMembership.user_id == access.principal.username)
    )).all())
    projects = {team_id: [] for team_id in ids}
    for team_id, name in (await db.execute(
        select(TeamProject.team_id, TeamProject.project_id)
        .join(Project, Project.name == TeamProject.project_id)
        .where(TeamProject.team_id.in_(ids), Project.tenant_id == access.principal.tenant_id)
        .order_by(TeamProject.project_id)
    )).all():
        projects[team_id].append(name)
    return {team_id: (counts.get(team_id, 0), roles.get(team_id), projects[team_id]) for team_id in ids}


async def team_project_link(db: AsyncSession, team_id: uuid.UUID, project: str, *, lock=False):
    stmt = select(TeamProject).where(TeamProject.team_id == team_id, TeamProject.project_id == project)
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()
