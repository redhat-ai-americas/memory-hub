"""Project lookup and human project summaries shared by Core clients."""

from sqlalchemy import and_, case, distinct, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.exceptions import ProjectQuotaExceededError
from memoryhub_core.models.campaign import Campaign, CampaignMembership
from memoryhub_core.models.contradiction import ContradictionReport
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.project import PROJECT_MANAGER_ROLES, PROJECT_WRITER_ROLES, Project, ProjectMembership


async def project_by_name(db: AsyncSession, name: str, tenant: str | None = None, *, lock=False):
    stmt = select(Project).where(Project.name == name)
    if tenant is not None:
        stmt = stmt.where(Project.tenant_id == tenant)
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def human_membership(db: AsyncSession, access: Access, name: str, *, admin=False, writer=False):
    """Lock and recheck the caller's live membership inside a mutation.

    ``admin`` asks for a managing role (owner or project manager) and
    ``writer`` for any role that may write; both also require that the
    project is not archived.
    """
    stmt = (
        select(ProjectMembership)
        .join(Project, ProjectMembership.project_id == Project.name)
        .where(
            Project.tenant_id == access.principal.tenant_id,
            ProjectMembership.project_id == name,
            ProjectMembership.user_id == access.principal.username,
        )
        .with_for_update(of=ProjectMembership)
    )
    if admin or writer:
        stmt = stmt.where(Project.archived_at.is_(None))
    rows = (await db.execute(stmt)).scalars().all()
    if admin:
        return any(row.role in PROJECT_MANAGER_ROLES for row in rows)
    if writer:
        return any(row.role in PROJECT_WRITER_ROLES for row in rows)
    return bool(rows)


async def membership_row(db: AsyncSession, name: str, user_id: str, *, lock=False):
    stmt = select(ProjectMembership).where(
        ProjectMembership.project_id == name, ProjectMembership.user_id == user_id,
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def project_write_state(db: AsyncSession, tenant: str, name: str, user_id: str, *, lock=False):
    """Return (archived, membership role) under the project row lock when requested."""
    project = await project_by_name(db, name, tenant, lock=lock)
    if project is None:
        return None
    membership = await membership_row(db, name, user_id, lock=lock)
    return project.archived, membership.role if membership is not None else None


async def assert_project_memory_capacity(
    db: AsyncSession, tenant: str, name: str, *, additional: int = 1,
) -> None:
    """Serialize project-memory inserts and enforce the configured current-row quota."""
    project = await project_by_name(db, name, tenant, lock=True)
    if project is None or project.memory_quota is None:
        return
    current = (await db.execute(
        select(func.count(MemoryNode.id)).where(
            MemoryNode.tenant_id == tenant,
            MemoryNode.scope == "project",
            MemoryNode.scope_id == name,
            MemoryNode.deleted_at.is_(None),
            MemoryNode.is_current.is_(True),
        )
    )).scalar_one()
    if current + additional > project.memory_quota:
        raise ProjectQuotaExceededError(name, project.memory_quota)


async def role_counts(db: AsyncSession, name: str) -> dict[str, int]:
    rows = (await db.execute(
        select(ProjectMembership.role, func.count())
        .where(ProjectMembership.project_id == name)
        .group_by(ProjectMembership.role)
    )).all()
    return dict(rows)


async def project_owners(db: AsyncSession, tenant: str, names: list[str]) -> dict[str, list[str]]:
    """Current owners for visible projects, batched and tenant constrained."""
    owners = {name: [] for name in names}
    if not names:
        return owners
    rows = (await db.execute(
        select(ProjectMembership.project_id, ProjectMembership.user_id)
        .join(Project, Project.name == ProjectMembership.project_id)
        .where(
            Project.tenant_id == tenant,
            Project.name.in_(names),
            ProjectMembership.role == "owner",
        )
        .order_by(ProjectMembership.project_id, ProjectMembership.user_id)
    )).all()
    for name, user_id in rows:
        owners[name].append(user_id)
    return owners


async def has_memories(db: AsyncSession, tenant: str, name: str) -> bool:
    """Any project memory row at all, deleted or historical versions included."""
    stmt = select(MemoryNode.id).where(
        MemoryNode.tenant_id == tenant, MemoryNode.scope == "project", MemoryNode.scope_id == name,
    ).limit(1)
    return (await db.execute(stmt)).first() is not None


async def own_project_stats(db: AsyncSession, access: Access, names: list[str]):
    """The caller's own current writes and open contradictions per project.

    Own writes count only memories the caller or the caller's agents wrote,
    never other people's activity.
    """
    if not names:
        return {}
    live = (
        MemoryNode.tenant_id == access.principal.tenant_id,
        MemoryNode.scope == "project",
        MemoryNode.scope_id.in_(names),
        MemoryNode.deleted_at.is_(None),
        MemoryNode.is_current.is_(True),
    )
    identities = sorted(access.identities)
    mine = or_(MemoryNode.actor_id.in_(identities),
               and_(MemoryNode.actor_id.is_(None), MemoryNode.owner_id.in_(identities)))
    rows = (await db.execute(
        select(
            MemoryNode.scope_id,
            func.count(distinct(MemoryNode.id)).filter(mine),
            func.count(distinct(ContradictionReport.id)).filter(mine),
        )
        .outerjoin(ContradictionReport, and_(
            ContradictionReport.memory_id == MemoryNode.id, ContradictionReport.resolved.is_(False),
        ))
        .where(*live)
        .group_by(MemoryNode.scope_id)
    )).all()
    stats = {name: (own, reports) for name, own, reports in rows}
    return {name: stats.get(name, (0, 0)) for name in names}


async def select_projects(db: AsyncSession, tenant: str, user_id: str | None, *, visibility="member"):
    """One tenant-bound project selection for human and agent transports."""
    memberships = select(ProjectMembership.project_id).where(ProjectMembership.user_id == user_id)
    stmt = select(Project).where(Project.tenant_id == tenant)
    if visibility == "member":
        if user_id is None:
            return []
        stmt = stmt.where(Project.name.in_(memberships))
    elif visibility == "open":
        stmt = stmt.where(or_(Project.invite_only.is_(False), Project.name.in_(memberships)))
    elif visibility != "all":
        raise ValueError("Invalid project visibility")
    return (await db.execute(stmt.order_by(Project.name))).scalars().all()


async def project_member_stats(db: AsyncSession, names: list[str], user_id: str | None):
    if not names:
        return {}
    rows = (await db.execute(
        select(ProjectMembership.project_id, func.count(), func.max(case(
            (ProjectMembership.user_id == user_id, ProjectMembership.role), else_=None,
        )))
        .where(ProjectMembership.project_id.in_(names))
        .group_by(ProjectMembership.project_id)
    )).all()
    return {name: (count, role) for name, count, role in rows}


async def project_memory_stats(db: AsyncSession, tenant: str, names: list[str]):
    """Batch current, undeleted counts and last-write times in one query."""
    if not names:
        return {}
    rows = (await db.execute(
        select(MemoryNode.scope_id, func.count(MemoryNode.id), func.max(MemoryNode.updated_at))
        .where(
            MemoryNode.tenant_id == tenant, MemoryNode.scope == "project",
            MemoryNode.scope_id.in_(names), MemoryNode.deleted_at.is_(None), MemoryNode.is_current.is_(True),
        )
        .group_by(MemoryNode.scope_id)
    )).all()
    return {name: (count, last_write) for name, count, last_write in rows}


async def project_summaries(db: AsyncSession, access: Access, projects: list[Project]):
    """Batch UI-only enrichment over the same selection and aggregates as MCP."""
    names = [project.name for project in projects]
    if not names:
        return {}
    members = await project_member_stats(db, names, access.principal.username)
    memories = await project_memory_stats(db, access.principal.tenant_id, names)
    rows = (await db.execute(
        select(CampaignMembership.project_id, Campaign)
        .join(Campaign, Campaign.id == CampaignMembership.campaign_id)
        .where(Campaign.tenant_id == access.principal.tenant_id, CampaignMembership.project_id.in_(names))
    )).all()
    campaigns = {name: [] for name in names}
    for name, campaign in rows:
        campaigns[name].append(campaign)
    return {name: (
        members.get(name, (0, None))[0], memories.get(name, (0, None)),
        campaigns[name], members.get(name, (0, None))[1],
    ) for name in names}


async def project_summary(db: AsyncSession, access: Access, project: Project):
    return (await project_summaries(db, access, [project]))[project.name]


async def visible_projects(db: AsyncSession, access: Access, *, mine=False):
    visibility = "member" if mine else "all" if access.principal.role == "admin" else "open"
    return await select_projects(db, access.principal.tenant_id, access.principal.username, visibility=visibility)


async def writable_by_human(db: AsyncSession, access: Access, node):
    """The same live membership check for memory and entity mutations."""
    if not access.can_write(node):
        return False
    return node.scope != "project" or await human_membership(
        db,
        access,
        node.scope_id,
        admin=access.principal.role == "admin",
        writer=True,
    )
