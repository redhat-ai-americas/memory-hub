"""Team creation, membership and roles for humans.

Dashboard administrators create teams and become their first lead. Leads
manage the roster; anyone may join an open team and leave any team, except
that a team always keeps at least one lead. Nothing here commits.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.exceptions import (
    TeamAlreadyExistsError,
    TeamMembershipError,
    TeamNotFoundError,
)
from memoryhub_core.models.team import TEAM_ROLES, Team, TeamMembership
from memoryhub_core.queries import teams as team_queries
from memoryhub_core.services.audit import stage_event

UNSET: Any = object()


def _audit(db: AsyncSession, access: Access, event_type: str, team: Team, **metadata) -> None:
    stage_event(
        db, actor_id=access.principal.username, tenant_id=access.principal.tenant_id,
        event_type=event_type, scope="team", owner_id=access.principal.username,
        metadata={"team_id": str(team.id), "team": team.name, **metadata},
    )


async def _team(db: AsyncSession, access: Access, team_id: uuid.UUID) -> Team:
    team = await team_queries.team_row(db, access, team_id, lock=True)
    if team is None:
        raise TeamNotFoundError(str(team_id))
    return team


async def _lead(db: AsyncSession, access: Access, team_id: uuid.UUID) -> Team:
    team = await _team(db, access, team_id)
    mine = await team_queries.team_membership(db, team_id, access.principal.username, lock=True)
    if mine is None or mine.role != "lead":
        raise TeamMembershipError("Only a team lead can manage this team")
    return team


async def create_team(
    db: AsyncSession, access: Access, name: str, *, description: str | None = None, invite_only: bool = False,
) -> Team:
    if access.principal.role != "admin":
        raise TeamMembershipError("Only administrators create teams")
    team = Team(tenant_id=access.principal.tenant_id, name=name, description=description,
                invite_only=invite_only, created_by=access.principal.username)
    try:
        async with db.begin_nested():
            db.add(team)
            await db.flush()
            db.add(TeamMembership(team_id=team.id, user_id=access.principal.username, role="lead",
                                  joined_by=access.principal.username))
    except IntegrityError:
        raise TeamAlreadyExistsError(name) from None
    _audit(db, access, "team.created", team)
    return team


async def update_team(
    db: AsyncSession, access: Access, team_id: uuid.UUID, *,
    name: Any = UNSET, description: Any = UNSET, invite_only: Any = UNSET,
) -> Team:
    team = await _lead(db, access, team_id)
    changes = {}
    for field, value in (("name", name), ("description", description), ("invite_only", invite_only)):
        if value is not UNSET and getattr(team, field) != value:
            changes[field] = {"from": getattr(team, field), "to": value}
            setattr(team, field, value)
    if changes:
        try:
            async with db.begin_nested():
                await db.flush()
        except IntegrityError:
            raise TeamAlreadyExistsError(name) from None
        _audit(db, access, "team.updated", team, changes=changes)
    return team


async def delete_team(db: AsyncSession, access: Access, team_id: uuid.UUID, *, confirm: str) -> None:
    team = await _lead(db, access, team_id)
    if confirm != team.name:
        raise ValueError("Confirmation does not match the team name")
    _audit(db, access, "team.deleted", team)
    await db.delete(team)
    await db.flush()


async def _add(db: AsyncSession, access: Access, team: Team, user_id: str, role: str, event: str) -> bool:
    if role not in TEAM_ROLES:
        raise TeamMembershipError(f"Unknown team role {role!r}")
    try:
        async with db.begin_nested():
            db.add(TeamMembership(team_id=team.id, user_id=user_id, role=role, joined_by=access.principal.username))
    except IntegrityError:
        return False
    _audit(db, access, event, team, user_id=user_id, role=role)
    return True


async def join_team(db: AsyncSession, access: Access, team_id: uuid.UUID) -> bool:
    team = await _team(db, access, team_id)
    if team.invite_only:
        raise TeamMembershipError("This team requires an invitation")
    return await _add(db, access, team, access.principal.username, "member", "team.member_joined")


async def add_team_member(db: AsyncSession, access: Access, team_id: uuid.UUID, user_id: str,
                          role: str = "member") -> bool:
    team = await _lead(db, access, team_id)
    return await _add(db, access, team, user_id, role, "team.member_added")


async def _guard_last_lead(db: AsyncSession, team_id: uuid.UUID, member: TeamMembership, new: str | None) -> None:
    if member.role == "lead" and new != "lead" and await team_queries.lead_count(db, team_id) <= 1:
        raise TeamMembershipError("A team keeps at least one lead")


async def set_team_role(db: AsyncSession, access: Access, team_id: uuid.UUID, user_id: str, role: str) -> None:
    if role not in TEAM_ROLES:
        raise TeamMembershipError(f"Unknown team role {role!r}")
    team = await _lead(db, access, team_id)
    member = await team_queries.team_membership(db, team_id, user_id, lock=True)
    if member is None:
        raise TeamNotFoundError(user_id)
    if member.role == role:
        return
    await _guard_last_lead(db, team_id, member, role)
    previous, member.role = member.role, role
    await db.flush()
    _audit(db, access, "team.member_role_changed", team, user_id=user_id, previous=previous, role=role)


async def remove_team_member(db: AsyncSession, access: Access, team_id: uuid.UUID, user_id: str) -> None:
    """A lead removes someone, or anyone leaves a team they belong to."""
    leaving = user_id == access.principal.username
    team = await (_team if leaving else _lead)(db, access, team_id)
    member = await team_queries.team_membership(db, team_id, user_id, lock=True)
    if member is None:
        raise TeamNotFoundError(user_id)
    await _guard_last_lead(db, team_id, member, None)
    await db.delete(member)
    await db.flush()
    _audit(db, access, "team.member_left" if leaving else "team.member_removed", team, user_id=user_id)
