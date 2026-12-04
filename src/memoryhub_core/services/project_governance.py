"""Project creation, settings, roles, archive state, deletion and enrollment.

The one Core owner of project mutations, for every transport: the dashboard,
MCP (``manage_project``) and the review queue all call these functions with
an ``ActorContext``. Each function locks the project row, rechecks the
actor's live membership, mutates and stages an audit event in the caller's
transaction. Nothing here commits: the transport commits once, so a failed
audit insert also rolls the change back.

Roles: "owner" and "admin" (project manager) manage the project, "member"
(contributor) writes, "viewer" reads. Only an owner grants or revokes
ownership; a project with owners always keeps at least one, and every
project keeps at least one manager.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.actor import ActorContext
from memoryhub_core.authorization.human import Access
from memoryhub_core.exceptions import (
    CampaignAlreadyExistsError,
    CampaignNotFoundError,
    LastAdminError,
    LastOwnerError,
    MembershipNotFoundError,
    ProjectAccessDeniedError,
    ProjectAlreadyExistsError,
    ProjectInviteOnlyError,
    ProjectNotEmptyError,
    ProjectNotFoundError,
    ProjectReadOnlyError,
    ProjectRoleError,
    ProjectStateError,
    TeamNotFoundError,
)
from memoryhub_core.models.campaign import Campaign, CampaignMembership
from memoryhub_core.models.project import (
    AGENT_LOADING_POLICIES,
    PROJECT_MANAGER_ROLES,
    PROJECT_ROLES,
    Project,
    ProjectMembership,
)
from memoryhub_core.models.team import TeamProject
from memoryhub_core.queries import campaigns as campaign_queries
from memoryhub_core.queries import projects as project_queries
from memoryhub_core.queries import teams as team_queries
from memoryhub_core.services.audit import stage_event

UNSET: Any = object()
MAX_TTL_DAYS = 3650


def _audit(db: AsyncSession, actor: ActorContext, event_type: str, project: str, **metadata) -> None:
    stage_event(
        db, actor_id=actor.actor_id, tenant_id=actor.tenant_id,
        event_type=event_type, scope="project", owner_id=actor.actor_id,
        metadata={"project_id": project, "via": actor.via, **metadata},
    )


async def _project(db: AsyncSession, actor: ActorContext, name: str) -> Project:
    project = await project_queries.project_by_name(db, name, actor.tenant_id, lock=True)
    if project is None:
        raise ProjectNotFoundError(name)
    return project


async def _manager(db: AsyncSession, actor: ActorContext, name: str, *, archived_ok=False) -> Project:
    """Lock the project and recheck the actor's live managing role."""
    project = await _project(db, actor, name)
    mine = await project_queries.membership_row(db, name, actor.actor_id, lock=True)
    if not actor.administers or mine is None or mine.role not in PROJECT_MANAGER_ROLES:
        raise ProjectAccessDeniedError(name)
    if project.archived and not archived_ok:
        raise ProjectReadOnlyError(name, "archived")
    return project


async def _is_owner(db: AsyncSession, actor: ActorContext, name: str) -> bool:
    mine = await project_queries.membership_row(db, name, actor.actor_id)
    return actor.administers and mine is not None and mine.role == "owner"


def _read_access(actor: ActorContext, name: str) -> Access:
    """Campaign and team links are dashboard actions; they need the person's read policy."""
    if actor.access is None:
        raise ProjectAccessDeniedError(name)
    return actor.access


async def _insert_member(db: AsyncSession, actor: ActorContext, name: str, user_id: str, role: str) -> bool:
    try:
        async with db.begin_nested():
            db.add(ProjectMembership(
                id=uuid.uuid4(), project_id=name, user_id=user_id, role=role, joined_by=actor.actor_id,
            ))
    except IntegrityError:
        return False
    return True


def validate_policy(policy: dict) -> dict:
    unknown = set(policy) - {"agent_loading", "default_ttl_days"}
    if unknown:
        raise ValueError(f"Unknown memory policy keys: {sorted(unknown)}")
    loading = policy.get("agent_loading")
    if loading is not None and loading not in AGENT_LOADING_POLICIES:
        raise ValueError(f"agent_loading must be one of {list(AGENT_LOADING_POLICIES)}")
    ttl = policy.get("default_ttl_days")
    if ttl is not None and (isinstance(ttl, bool) or not isinstance(ttl, int) or not 0 < ttl <= MAX_TTL_DAYS):
        raise ValueError(f"default_ttl_days must be between 1 and {MAX_TTL_DAYS}")
    return {key: value for key, value in policy.items() if value is not None}


async def update_settings(
    db: AsyncSession, actor: ActorContext, name: str, *,
    description: Any = UNSET, invite_only: Any = UNSET, memory_quota: Any = UNSET, memory_policy: Any = UNSET,
) -> Project:
    project = await _manager(db, actor, name)
    changes = {}
    if memory_quota is not UNSET and memory_quota is not None and (
        isinstance(memory_quota, bool) or not isinstance(memory_quota, int) or memory_quota < 1
    ):
        raise ValueError("memory_quota must be a positive integer or null")
    if memory_policy is not UNSET:
        memory_policy = validate_policy(memory_policy or {})
    for field, value in (("description", description), ("invite_only", invite_only),
                         ("memory_quota", memory_quota), ("memory_policy", memory_policy)):
        if value is not UNSET and getattr(project, field) != value:
            changes[field] = {"from": getattr(project, field), "to": value}
            setattr(project, field, value)
    if changes:
        project.updated_at = datetime.now(UTC)
        project.updated_by = actor.actor_id
        await db.flush()
        _audit(db, actor, "project.settings_changed", name, changes=changes)
    return project


async def create_project(
    db: AsyncSession, actor: ActorContext, name: str, *, description: str | None = None,
    invite_only: bool = False, members: tuple[tuple[str, str], ...] = (),
) -> Project:
    """Create a project with its creator as owner, plus optional members (user_id, role).

    Only an actor the transport lets administer projects creates one. A
    project name is unique across tenants.
    """
    if not actor.administers:
        raise ProjectAccessDeniedError(name)
    for _, role in members:
        if role not in PROJECT_ROLES:
            raise ProjectRoleError(f"Unknown project role {role!r}")
    if await project_queries.project_by_name(db, name) is not None:
        raise ProjectAlreadyExistsError(name)
    project = Project(name=name, description=description, invite_only=invite_only,
                      tenant_id=actor.tenant_id, created_by=actor.actor_id)
    try:
        async with db.begin_nested():
            db.add(project)
            db.add(ProjectMembership(
                id=uuid.uuid4(), project_id=name, user_id=actor.actor_id, role="owner", joined_by=actor.actor_id,
            ))
    except IntegrityError:
        raise ProjectAlreadyExistsError(name) from None
    _audit(db, actor, "project.created", name, invite_only=invite_only)
    for user_id, role in members:
        if user_id == actor.actor_id or not await _insert_member(db, actor, name, user_id, role):
            raise ProjectStateError(f"'{user_id}' is already a member of project '{name}'")
        _audit(db, actor, "project.member_added", name, user_id=user_id, role=role)
    return project


async def _guard_role_loss(db: AsyncSession, name: str, current: str, new: str | None) -> None:
    """Keep a manager on every project and an owner on projects that have owners."""
    counts = await project_queries.role_counts(db, name)
    if current == "owner" and new != "owner" and counts.get("owner", 0) <= 1:
        raise LastOwnerError(name)
    managers = sum(counts.get(role, 0) for role in PROJECT_MANAGER_ROLES)
    if current in PROJECT_MANAGER_ROLES and new not in PROJECT_MANAGER_ROLES and managers <= 1:
        raise LastAdminError(name)


async def add_member(db: AsyncSession, actor: ActorContext, name: str, user_id: str, role: str = "member") -> bool:
    """Add a person or agent; False when the membership already exists."""
    if role not in PROJECT_ROLES:
        raise ProjectRoleError(f"Unknown project role {role!r}")
    await _manager(db, actor, name)
    if role == "owner" and not await _is_owner(db, actor, name):
        raise ProjectAccessDeniedError(name)
    if not await _insert_member(db, actor, name, user_id, role):
        return False
    _audit(db, actor, "project.member_added", name, user_id=user_id, role=role)
    return True


async def set_member_role(db: AsyncSession, actor: ActorContext, name: str, user_id: str, role: str) -> str:
    """Change one membership's role and return the previous role."""
    if role not in PROJECT_ROLES:
        raise ProjectRoleError(f"Unknown project role {role!r}")
    await _manager(db, actor, name)
    member = await project_queries.membership_row(db, name, user_id, lock=True)
    if member is None:
        raise MembershipNotFoundError(name, user_id)
    previous = member.role
    if previous == role:
        return previous
    if "owner" in (previous, role) and not await _is_owner(db, actor, name):
        raise ProjectAccessDeniedError(name)
    await _guard_role_loss(db, name, previous, role)
    member.role = role
    await db.flush()
    _audit(db, actor, "project.member_role_changed", name, user_id=user_id, previous=previous, role=role)
    return previous


async def remove_member(db: AsyncSession, actor: ActorContext, name: str, user_id: str) -> None:
    """A manager removes someone else, or anyone leaves a project they belong to."""
    leaving = user_id == actor.actor_id
    if leaving:
        await _project(db, actor, name)
    else:
        await _manager(db, actor, name)
    member = await project_queries.membership_row(db, name, user_id, lock=True)
    if member is None:
        raise MembershipNotFoundError(name, user_id)
    if member.role == "owner" and not leaving and not await _is_owner(db, actor, name):
        raise ProjectAccessDeniedError(name)
    await _guard_role_loss(db, name, member.role, None)
    await db.delete(member)
    await db.flush()
    _audit(db, actor, "project.member_left" if leaving else "project.member_removed", name,
           user_id=user_id, role=member.role)


async def join_project(db: AsyncSession, actor: ActorContext, name: str) -> bool:
    """Self-enrollment as a contributor in an open, active project."""
    project = await project_queries.project_by_name(db, name, actor.tenant_id, lock=True)
    if project is None:
        raise ProjectNotFoundError(name)
    if project.invite_only:
        raise ProjectInviteOnlyError(name)
    if project.archived:
        raise ProjectReadOnlyError(name, "archived")
    if not await _insert_member(db, actor, name, actor.actor_id, "member"):
        return False
    _audit(db, actor, "project.member_joined", name, user_id=actor.actor_id, role="member")
    return True


async def archive_project(db: AsyncSession, actor: ActorContext, name: str) -> Project:
    project = await _manager(db, actor, name, archived_ok=True)
    if project.archived:
        raise ProjectStateError(f"Project '{name}' is already archived")
    project.archived_at = datetime.now(UTC)
    project.archived_by = actor.actor_id
    await db.flush()
    _audit(db, actor, "project.archived", name)
    return project


async def unarchive_project(db: AsyncSession, actor: ActorContext, name: str) -> Project:
    project = await _manager(db, actor, name, archived_ok=True)
    if not project.archived:
        raise ProjectStateError(f"Project '{name}' is not archived")
    previous = {"archived_at": project.archived_at.isoformat(), "archived_by": project.archived_by}
    project.archived_at = None
    project.archived_by = None
    await db.flush()
    _audit(db, actor, "project.unarchived", name, **previous)
    return project


async def delete_project(db: AsyncSession, actor: ActorContext, name: str, *, confirm: str) -> None:
    """Delete an archived, empty project with its memberships and links.

    ``confirm`` must repeat the project name. Owners delete; a manager may
    delete only a project that has no owner. Memories are never deleted here:
    a project that still has any memory row, deleted or historical included,
    is refused, so its content goes through the memory lifecycle first.
    """
    if confirm != name:
        raise ValueError("Confirmation does not match the project name")
    project = await _manager(db, actor, name, archived_ok=True)
    counts = await project_queries.role_counts(db, name)
    if counts.get("owner", 0) and not await _is_owner(db, actor, name):
        raise ProjectAccessDeniedError(name)
    if not project.archived:
        raise ProjectStateError(f"Project '{name}' must be archived before it is deleted")
    if await project_queries.has_memories(db, actor.tenant_id, name):
        raise ProjectNotEmptyError(name)
    members = sum(counts.values())
    enrolled = (await db.execute(delete(CampaignMembership).where(CampaignMembership.project_id == name))).rowcount
    teams = (await db.execute(delete(TeamProject).where(TeamProject.project_id == name))).rowcount
    await db.execute(delete(ProjectMembership).where(ProjectMembership.project_id == name))
    archived_by = project.archived_by
    await db.delete(project)
    await db.flush()
    _audit(db, actor, "project.deleted", name, archived_by=archived_by, members=members,
           campaigns=enrolled, teams=teams)


async def enroll_campaign(db: AsyncSession, actor: ActorContext, name: str, campaign_id: uuid.UUID) -> bool:
    await _manager(db, actor, name)
    campaign = await campaign_queries.campaign_row(db, _read_access(actor, name), campaign_id, lock=True)
    if campaign is None:
        raise ProjectStateError("Campaign not found")
    if campaign.status != "active":
        raise ProjectStateError(f"Campaign '{campaign.name}' is not active")
    try:
        async with db.begin_nested():
            db.add(CampaignMembership(campaign_id=campaign_id, project_id=name, enrolled_by=actor.actor_id))
    except IntegrityError:
        return False
    _audit(db, actor, "project.campaign_enrolled", name, campaign_id=str(campaign_id))
    return True


async def leave_campaign(db: AsyncSession, actor: ActorContext, name: str, campaign_id: uuid.UUID) -> None:
    await _manager(db, actor, name)
    row = await campaign_queries.enrollment(db, campaign_id, name, lock=True)
    if row is None or await campaign_queries.campaign_row(db, _read_access(actor, name), campaign_id) is None:
        raise ProjectStateError("Project is not enrolled in this campaign")
    await db.delete(row)
    await db.flush()
    _audit(db, actor, "project.campaign_left", name, campaign_id=str(campaign_id))


def _campaign_audit(db: AsyncSession, actor: ActorContext, event_type: str, campaign: Campaign, **changes) -> None:
    stage_event(
        db, actor_id=actor.actor_id, tenant_id=actor.tenant_id, event_type=event_type,
        scope="campaign", owner_id=actor.actor_id,
        metadata={"campaign_id": str(campaign.id), "via": actor.via, **changes},
    )


def _campaign_state(campaign: Campaign) -> dict:
    return {
        "description": campaign.description,
        "default_ttl_days": campaign.default_ttl.days if campaign.default_ttl else None,
        "status": campaign.status,
    }


async def create_campaign(
    db: AsyncSession, actor: ActorContext, *, name: str, description: str | None = None,
    default_ttl_days: int | None = None,
) -> Campaign:
    """Create a tenant campaign and stage its audit in the caller's transaction."""
    if not actor.administers:
        raise ProjectAccessDeniedError(name)
    if not name.strip() or default_ttl_days is not None and not 1 <= default_ttl_days <= MAX_TTL_DAYS:
        raise ValueError("Invalid campaign name or TTL")
    campaign = Campaign(
        name=name.strip(), description=description, tenant_id=actor.tenant_id,
        default_ttl=timedelta(days=default_ttl_days) if default_ttl_days else None,
    )
    try:
        async with db.begin_nested():
            db.add(campaign)
            await db.flush()
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "uq_campaigns_tenant_name" or "uq_campaigns_tenant_name" in str(exc.orig):
            raise CampaignAlreadyExistsError(name) from exc
        raise
    _campaign_audit(db, actor, "campaign.created", campaign, name=campaign.name)
    return campaign


async def update_campaign(
    db: AsyncSession, actor: ActorContext, campaign_id: uuid.UUID, *,
    description: Any = UNSET, default_ttl_days: Any = UNSET,
    status: Any = UNSET,
) -> Campaign:
    """Edit an active campaign or complete/archive it under a row lock."""
    if not actor.administers:
        raise ProjectAccessDeniedError(str(campaign_id))
    campaign = await campaign_queries.campaign_for_tenant(db, actor.tenant_id, campaign_id, lock=True)
    if campaign is None:
        raise CampaignNotFoundError(campaign_id)
    if campaign.status != "active":
        raise ProjectStateError("Completed or archived campaigns cannot be changed")
    if default_ttl_days is not UNSET and default_ttl_days is not None and not 1 <= default_ttl_days <= MAX_TTL_DAYS:
        raise ValueError("Invalid campaign TTL")
    if status is not UNSET and status not in {"active", "completed", "archived"}:
        raise ValueError("Invalid campaign status")
    before = _campaign_state(campaign)
    if description is not UNSET:
        campaign.description = description
    if default_ttl_days is not UNSET:
        campaign.default_ttl = timedelta(days=default_ttl_days) if default_ttl_days else None
    if status is not UNSET:
        campaign.status = status
    after = _campaign_state(campaign)
    if before != after:
        _campaign_audit(db, actor, "campaign.updated", campaign, before=before, after=after)
    return campaign


async def link_team(db: AsyncSession, actor: ActorContext, name: str, team_id: uuid.UUID) -> bool:
    """Record that a team works on a project; this grants no project access."""
    await _manager(db, actor, name)
    if await team_queries.team_row(db, _read_access(actor, name), team_id, lock=True) is None:
        raise TeamNotFoundError(str(team_id))
    try:
        async with db.begin_nested():
            db.add(TeamProject(team_id=team_id, project_id=name, linked_by=actor.actor_id))
    except IntegrityError:
        return False
    _audit(db, actor, "project.team_linked", name, team_id=str(team_id))
    return True


async def unlink_team(db: AsyncSession, actor: ActorContext, name: str, team_id: uuid.UUID) -> None:
    await _manager(db, actor, name)
    link = await team_queries.team_project_link(db, team_id, name, lock=True)
    if link is None:
        raise TeamNotFoundError(str(team_id))
    await db.delete(link)
    await db.flush()
    _audit(db, actor, "project.team_unlinked", name, team_id=str(team_id))
