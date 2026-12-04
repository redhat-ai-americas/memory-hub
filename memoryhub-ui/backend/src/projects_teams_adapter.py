"""Project settings, roles, archive state, campaigns and teams for the dashboard.

Thin HTTP layer over ``memoryhub_core.services.project_governance`` and
``memoryhub_core.services.teams``: Core locks, rechecks live roles, mutates
and stages the audit row; this module validates bodies, maps errors and
commits once.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from memoryhub_core.authorization.actor import ActorContext
from memoryhub_core.models.project import PROJECT_ROLE_LABELS, PROJECT_ROLES
from memoryhub_core.queries import campaigns as campaign_queries
from memoryhub_core.queries import projects as project_queries
from memoryhub_core.queries import teams as team_queries
from memoryhub_core.services import project_governance, teams
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import AccessDep
from src.config import Settings, get_settings
from src.database import get_db
from src.human_adapters import _known_member
from src.project_errors import project_errors

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
_actor = ActorContext.from_access  # the person, as the project governance actor


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MemoryPolicyBody(StrictBody):
    agent_loading: Literal["eager", "on_demand", "off"] | None = None
    default_ttl_days: int | None = Field(default=None, ge=1, le=project_governance.MAX_TTL_DAYS)


class ProjectSettingsBody(StrictBody):
    description: str | None = Field(default=None, max_length=4000)
    invite_only: bool | None = None
    memory_quota: int | None = Field(default=None, ge=1)
    memory_policy: MemoryPolicyBody | None = None


class RoleBody(StrictBody):
    role: Literal["owner", "admin", "member", "viewer"]


class ConfirmBody(StrictBody):
    confirm: str = Field(min_length=1, max_length=255)


class CampaignLinkBody(StrictBody):
    campaign_id: uuid.UUID


class CampaignCreateBody(StrictBody):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    default_ttl_days: int | None = Field(default=None, ge=1, le=project_governance.MAX_TTL_DAYS)


class CampaignPatchBody(StrictBody):
    description: str | None = Field(default=None, max_length=4000)
    default_ttl_days: int | None = Field(default=None, ge=1, le=project_governance.MAX_TTL_DAYS)
    status: Literal["active", "completed", "archived"] | None = None


class TeamLinkBody(StrictBody):
    team_id: uuid.UUID


class TeamCreateBody(StrictBody):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    invite_only: bool = False


class TeamUpdateBody(StrictBody):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    invite_only: bool | None = None


class TeamMemberBody(StrictBody):
    user_id: str = Field(min_length=1, max_length=255)
    role: Literal["lead", "member"] = "member"


class TeamRoleBody(StrictBody):
    role: Literal["lead", "member"]


def _project_view(project) -> dict:
    return {
        "name": project.name,
        "description": project.description,
        "invite_only": project.invite_only,
        "memory_quota": project.memory_quota,
        "memory_policy": project.memory_policy or {},
        "archived": project.archived,
        "archived_at": project.archived_at,
        "archived_by": project.archived_by,
    }


@router.patch("/api/projects/{name}")
async def update_project_settings(name: str, body: ProjectSettingsBody, db: DbDep, access: AccessDep):
    fields = body.model_fields_set
    if "invite_only" in fields and body.invite_only is None:
        raise HTTPException(status_code=422, detail="invite_only cannot be null")
    changes = {field: getattr(body, field) for field in fields if field != "memory_policy"}
    if "memory_policy" in fields:
        changes["memory_policy"] = body.memory_policy.model_dump(exclude_none=True) if body.memory_policy else {}
    with project_errors():
        project = await project_governance.update_settings(db, _actor(access), name, **changes)
    await db.commit()
    return _project_view(project)


@router.patch("/api/projects/{name}/members/{user_id}")
async def change_member_role(name: str, user_id: str, body: RoleBody, db: DbDep, access: AccessDep):
    with project_errors():
        previous = await project_governance.set_member_role(db, _actor(access), name, user_id, body.role)
    await db.commit()
    return {"user_id": user_id, "role": body.role, "role_label": PROJECT_ROLE_LABELS[body.role],
            "previous": previous}


@router.post("/api/projects/{name}/join")
async def join_project(name: str, db: DbDep, access: AccessDep):
    with project_errors():
        joined = await project_governance.join_project(db, _actor(access), name)
    if not joined:
        raise HTTPException(status_code=409, detail="Already a project member")
    await db.commit()
    return {"ok": True, "role": "member"}


@router.post("/api/projects/{name}/archive")
async def archive_project(name: str, db: DbDep, access: AccessDep):
    with project_errors():
        project = await project_governance.archive_project(db, _actor(access), name)
    await db.commit()
    return _project_view(project)


@router.post("/api/projects/{name}/unarchive")
async def unarchive_project(name: str, db: DbDep, access: AccessDep):
    with project_errors():
        project = await project_governance.unarchive_project(db, _actor(access), name)
    await db.commit()
    return _project_view(project)


@router.post("/api/projects/{name}/delete", status_code=204)
async def delete_project(name: str, body: ConfirmBody, db: DbDep, access: AccessDep):
    with project_errors():
        await project_governance.delete_project(db, _actor(access), name, confirm=body.confirm)
    await db.commit()


@router.post("/api/projects/{name}/campaigns")
async def enroll_campaign(name: str, body: CampaignLinkBody, db: DbDep, access: AccessDep):
    with project_errors():
        enrolled = await project_governance.enroll_campaign(db, _actor(access), name, body.campaign_id)
    if not enrolled:
        raise HTTPException(status_code=409, detail="Project is already enrolled")
    await db.commit()
    return {"ok": True}


@router.delete("/api/projects/{name}/campaigns/{campaign_id}", status_code=204)
async def leave_campaign(name: str, campaign_id: uuid.UUID, db: DbDep, access: AccessDep):
    with project_errors():
        await project_governance.leave_campaign(db, _actor(access), name, campaign_id)
    await db.commit()


@router.post("/api/projects/{name}/teams")
async def link_team(name: str, body: TeamLinkBody, db: DbDep, access: AccessDep):
    with project_errors():
        linked = await project_governance.link_team(db, _actor(access), name, body.team_id)
    if not linked:
        raise HTTPException(status_code=409, detail="Team is already linked")
    await db.commit()
    return {"ok": True}


@router.delete("/api/projects/{name}/teams/{team_id}", status_code=204)
async def unlink_team(name: str, team_id: uuid.UUID, db: DbDep, access: AccessDep):
    with project_errors():
        await project_governance.unlink_team(db, _actor(access), name, team_id)
    await db.commit()


@router.get("/api/project-roles")
async def project_roles(access: AccessDep):
    """Role names exactly as the backend stores and enforces them."""
    return {"items": [{"role": role, "label": PROJECT_ROLE_LABELS[role]} for role in PROJECT_ROLES]}


@router.get("/api/campaigns")
async def list_campaigns(db: DbDep, access: AccessDep):
    campaigns = await campaign_queries.visible_campaigns(db, access)
    projects = await campaign_queries.enrolled_projects(db, access, [c.id for c in campaigns])
    mine = sorted(access.human_projects)
    return {"items": [{
        "id": str(c.id),
        "name": c.name,
        "description": c.description,
        "status": c.status,
        "default_ttl_days": c.default_ttl.days if c.default_ttl else None,
        "projects": projects[c.id],
        "my_projects": [p for p in projects[c.id] if p in mine],
        "enrollable": c.status == "active",
    } for c in campaigns]}


def _campaign_view(campaign) -> dict:
    return {
        "id": str(campaign.id), "name": campaign.name, "description": campaign.description,
        "status": campaign.status,
        "default_ttl_days": campaign.default_ttl.days if campaign.default_ttl else None,
    }


@router.post("/api/campaigns", status_code=201)
async def create_campaign(body: CampaignCreateBody, db: DbDep, access: AccessDep):
    with project_errors():
        campaign = await project_governance.create_campaign(db, _actor(access), **body.model_dump())
        await db.commit()
    return _campaign_view(campaign)


@router.patch("/api/campaigns/{campaign_id}")
async def update_campaign(campaign_id: uuid.UUID, body: CampaignPatchBody, db: DbDep, access: AccessDep):
    if not body.model_fields_set:
        raise HTTPException(status_code=422, detail="No campaign changes supplied")
    with project_errors():
        campaign = await project_governance.update_campaign(
            db, _actor(access), campaign_id, **body.model_dump(exclude_unset=True),
        )
        await db.commit()
    return _campaign_view(campaign)


async def _team_views(db: AsyncSession, access, rows) -> list[dict]:
    summaries = await team_queries.team_summaries(db, access, rows)
    visible = {p.name for p in await project_queries.visible_projects(db, access)}
    views = []
    for team in rows:
        count, my_role, projects = summaries[team.id]
        views.append({
            "id": str(team.id),
            "name": team.name,
            "description": team.description,
            "invite_only": team.invite_only,
            "created_at": team.created_at,
            "members": count,
            "my_role": my_role,
            # Invite-only project names stay hidden from people outside them.
            "projects": [p for p in projects if p in visible],
            "can_join": my_role is None and not team.invite_only,
            "can_manage": my_role == "lead",
        })
    return views


@router.get("/api/teams")
async def list_teams(db: DbDep, access: AccessDep, mine: bool = Query(False)):
    rows = await team_queries.visible_teams(db, access, mine=mine)
    items = await _team_views(db, access, rows)
    return {"items": items, "total": len(items), "can_create": access.principal.role == "admin"}


async def _visible_team(db: AsyncSession, access, team_id: uuid.UUID):
    team = await team_queries.team_row(db, access, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="Team not found")
    return team


@router.get("/api/teams/{team_id}")
async def team_detail(team_id: uuid.UUID, db: DbDep, access: AccessDep):
    team = await _visible_team(db, access, team_id)
    [view] = await _team_views(db, access, [team])
    view["members_list"] = [
        {"user_id": m.user_id, "role": m.role, "joined_at": m.joined_at}
        for m in await team_queries.team_members(db, team.id)
    ]
    return view


@router.post("/api/teams", status_code=201)
async def create_team(body: TeamCreateBody, db: DbDep, access: AccessDep):
    with project_errors():
        team = await teams.create_team(db, access, body.name, description=body.description,
                                       invite_only=body.invite_only)
    await db.commit()
    return {"id": str(team.id), "name": team.name}


@router.patch("/api/teams/{team_id}")
async def update_team(team_id: uuid.UUID, body: TeamUpdateBody, db: DbDep, access: AccessDep):
    fields = body.model_fields_set
    if any(field in fields and getattr(body, field) is None for field in ("name", "invite_only")):
        raise HTTPException(status_code=422, detail="name and invite_only cannot be null")
    with project_errors():
        team = await teams.update_team(db, access, team_id, **{f: getattr(body, f) for f in fields})
    await db.commit()
    return {"id": str(team.id), "name": team.name, "description": team.description, "invite_only": team.invite_only}


@router.post("/api/teams/{team_id}/delete", status_code=204)
async def delete_team(team_id: uuid.UUID, body: ConfirmBody, db: DbDep, access: AccessDep):
    with project_errors():
        await teams.delete_team(db, access, team_id, confirm=body.confirm)
    await db.commit()


@router.post("/api/teams/{team_id}/join")
async def join_team(team_id: uuid.UUID, db: DbDep, access: AccessDep):
    with project_errors():
        joined = await teams.join_team(db, access, team_id)
    if not joined:
        raise HTTPException(status_code=409, detail="Already a team member")
    await db.commit()
    return {"ok": True}


@router.post("/api/teams/{team_id}/members")
async def add_team_member(team_id: uuid.UUID, body: TeamMemberBody, db: DbDep, settings: SettingsDep,
                          access: AccessDep):
    if not await _known_member(db, settings, access.principal.tenant_id, body.user_id):
        raise HTTPException(status_code=422, detail="Unknown team member")
    with project_errors():
        added = await teams.add_team_member(db, access, team_id, body.user_id, body.role)
    if not added:
        raise HTTPException(status_code=409, detail="Team member already exists")
    await db.commit()
    return {"ok": True}


@router.patch("/api/teams/{team_id}/members/{user_id}")
async def change_team_role(team_id: uuid.UUID, user_id: str, body: TeamRoleBody, db: DbDep, access: AccessDep):
    with project_errors():
        await teams.set_team_role(db, access, team_id, user_id, body.role)
    await db.commit()
    return {"user_id": user_id, "role": body.role}


@router.delete("/api/teams/{team_id}/members/{user_id}", status_code=204)
async def remove_team_member(team_id: uuid.UUID, user_id: str, db: DbDep, access: AccessDep):
    with project_errors():
        await teams.remove_team_member(db, access, team_id, user_id)
    await db.commit()
