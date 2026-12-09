"""Project membership resolution and auto-enrollment for RBAC.

Provides helpers that resolve which projects a user has access to,
based on project_memberships rows. Used by the authz layer and search
filters to include project-scoped memories in results.

Also provides auto-enrollment: when a user writes to a project they
are not yet a member of, ``ensure_project_membership`` creates the
project (if needed) and the membership row automatically — unless the
project is invite-only.
"""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.exceptions import ProjectReadOnlyError
from memoryhub_core.models.project import Project, ProjectMembership
from memoryhub_core.queries.projects import (
    membership_row,
    project_by_name,
    project_member_stats,
    project_memory_stats,
    select_projects,
)
from memoryhub_core.services.exceptions import (
    MembershipNotFoundError,
    ProjectInviteOnlyError,
    ProjectNotFoundError,
)

logger = logging.getLogger(__name__)


async def get_projects_for_user(
    session: AsyncSession,
    user_id: str,
) -> set[str]:
    """Return the set of project IDs the user is a member of.

    Used by the search and authz layers to filter project-scoped memories.
    A user sees only memories whose scope_id matches one of their projects.
    """
    stmt = (
        select(ProjectMembership.project_id)
        .where(ProjectMembership.user_id == user_id)
    )
    result = await session.execute(stmt)
    return {row[0] for row in result.all()}


async def get_projects_for_user_in_tenant(
    session: AsyncSession,
    user_id: str,
    tenant_id: str,
) -> set[str]:
    """Return the user's project memberships within one tenant."""
    stmt = (
        select(ProjectMembership.project_id)
        .join(Project, ProjectMembership.project_id == Project.name)
        .where(
            ProjectMembership.user_id == user_id,
            Project.tenant_id == tenant_id,
        )
    )
    result = await session.execute(stmt)
    return {row[0] for row in result.all()}

async def assert_project_membership(
    session: AsyncSession,
    user_id: str,
    project_id: str,
    tenant_id: str
) -> None:
    """Assert that a user is a member of a project, raising an error if not.

    Raises MembershipNotFoundError if the user is not a member of the project_id in tenant_id.
    """
    membership = select(ProjectMembership.id).join(
        Project, ProjectMembership.project_id == Project.name
    ).where(
        ProjectMembership.user_id == user_id,
        ProjectMembership.project_id == project_id,
        Project.name == project_id,
        Project.tenant_id == tenant_id,
    )
    if not (await session.execute(membership)).first():
        raise MembershipNotFoundError(project_id, user_id)


async def get_project(
    session: AsyncSession,
    project_name: str,
) -> Project | None:
    """Fetch a project by name, or None if it doesn't exist."""
    return await project_by_name(session, project_name)


async def ensure_project_membership(
    session: AsyncSession,
    project_id: str,
    user_id: str,
    tenant_id: str,
    description: str | None = None,
) -> tuple[set[str], bool]:
    """Ensure the user is a member of the project, auto-enrolling if allowed.

    Returns:
        A tuple of (project_ids, was_auto_enrolled) where project_ids is
        the user's full set of project memberships after any enrollment.

    Raises:
        ProjectInviteOnlyError: If the project exists and is invite-only.
        ProjectReadOnlyError: If the project is archived or the membership
            is a viewer grant; this function backs project writes.
    """
    project = await project_by_name(session, project_id, tenant_id, lock=True)
    if project is None and await project_by_name(session, project_id) is not None:
        raise ProjectNotFoundError(project_id)
    if project is not None and project.archived:
        raise ProjectReadOnlyError(project_id, "archived")

    # Fast path: user is already a member.
    project_ids = await get_projects_for_user_in_tenant(session, user_id, tenant_id)
    if project_id in project_ids:
        membership = await membership_row(session, project_id, user_id, lock=True)
        role = membership.role if membership is not None else None
        if role == "viewer":
            raise ProjectReadOnlyError(project_id, "viewer")
        return project_ids, False

    # Fetch or create the project.
    if project is not None and project.invite_only:
        raise ProjectInviteOnlyError(project_id)

    if project is None:
        project = Project(
            name=project_id,
            description=description,
            created_by=user_id,
            tenant_id=tenant_id,
        )
        session.add(project)
        try:
            await session.flush()
        except IntegrityError:
            # Concurrent creation — project was created by another session.
            await session.rollback()
            project = await project_by_name(session, project_id, tenant_id, lock=True)
            if project is None:
                raise ProjectNotFoundError(project_id) from None
            if project.archived:
                raise ProjectReadOnlyError(project_id, "archived") from None
            if project is not None and project.invite_only:
                raise ProjectInviteOnlyError(project_id) from None

    # Create the membership.
    membership = ProjectMembership(
        id=uuid.uuid4(),
        project_id=project_id,
        user_id=user_id,
        joined_by="auto-enroll",
    )
    session.add(membership)
    try:
        await session.flush()
    except IntegrityError:
        # Concurrent enrollment — membership was created by another session.
        await session.rollback()
        project = await project_by_name(session, project_id, tenant_id, lock=True)
        if project is None:
            raise ProjectNotFoundError(project_id) from None
        if project.archived:
            raise ProjectReadOnlyError(project_id, "archived") from None
        membership = await membership_row(session, project_id, user_id, lock=True)
        if membership is None:
            raise
        if membership.role == "viewer":
            raise ProjectReadOnlyError(project_id, "viewer") from None

    logger.info(
        "Auto-enrolled user %r in project %r", user_id, project_id,
    )

    # Re-query to get the authoritative membership set.
    project_ids = await get_projects_for_user_in_tenant(session, user_id, tenant_id)
    return project_ids, True


async def get_project_members(
    session: AsyncSession,
    project_name: str,
) -> list[dict]:
    """Return all members of a project with their roles.

    Raises:
        ProjectNotFoundError: If the project does not exist.
    """
    project = await get_project(session, project_name)
    if project is None:
        raise ProjectNotFoundError(project_name)

    stmt = (
        select(ProjectMembership)
        .where(ProjectMembership.project_id == project_name)
        .order_by(ProjectMembership.joined_at)
    )
    result = await session.execute(stmt)
    members = result.scalars().all()

    return [
        {
            "user_id": m.user_id,
            "role": m.role,
            "joined_at": m.joined_at.isoformat() if m.joined_at else None,
        }
        for m in members
    ]


async def list_projects_for_tenant(
    session: AsyncSession,
    tenant_id: str,
    user_id: str | None = None,
    include_all_open: bool = False,
) -> list[dict]:
    """List projects visible to a user within a tenant.

    Args:
        tenant_id: Tenant boundary for project visibility.
        user_id: The requesting user. Required when include_all_open=False.
        include_all_open: If True, return all open projects in the tenant
            (with an ``is_member`` flag), plus any invite-only projects the
            user belongs to. If False, return only the user's projects.

    Returns:
        List of project dicts with keys: name, description, invite_only,
        created_at, created_by, is_member.
    """
    projects = await select_projects(
        session, tenant_id, user_id, visibility="open" if include_all_open else "member",
    )
    names = [project.name for project in projects]
    memberships = await project_member_stats(session, names, user_id)
    counts = await project_memory_stats(session, tenant_id, names)
    return [{
        "name": project.name,
        "description": project.description,
        "invite_only": project.invite_only,
        "created_at": project.created_at.isoformat() if project.created_at else None,
        "created_by": project.created_by,
        "is_member": memberships.get(project.name, (0, None))[1] is not None,
        "memory_count": counts.get(project.name, (0, None))[0],
    } for project in projects]


async def memory_counts(
    session: AsyncSession,
    tenant_id: str,
    project_names: list[str],
) -> dict[str, int]:
    """Count current project-scoped memories per project in one query."""
    rows = await project_memory_stats(session, tenant_id, project_names)
    return {name: count for name, (count, _last_write) in rows.items()}
