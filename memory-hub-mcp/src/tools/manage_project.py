"""Consolidated project management tool (#166).

Replaces the previous list_projects tool. Provides list, create, describe,
add_member, and remove_member actions in a single tool, following Anthropic's
guidance on consolidating related operations.
"""

import logging
from typing import Annotated, Any

from fastmcp import Context
from fastmcp.exceptions import ToolError
from pydantic import Field
from src.core.app import mcp
from src.core.authz import (
    AuthenticationError,
    get_claims_from_context,
    get_tenant_filter,
)
from src.tools._deps import get_db_session, release_db_session

from memoryhub_core.authorization.actor import ActorContext
from memoryhub_core.exceptions import (
    LastAdminError,
    LastOwnerError,
    MembershipNotFoundError,
    ProjectAccessDeniedError,
    ProjectAlreadyExistsError,
    ProjectNotFoundError,
    ProjectReadOnlyError,
    ProjectRoleError,
    ProjectStateError,
)
from memoryhub_core.models.project import PROJECT_ROLES
from memoryhub_core.queries import projects as project_queries
from memoryhub_core.services import project_governance
from memoryhub_core.services.project import (
    get_project,
    get_project_members,
    list_projects_for_tenant,
    memory_counts,
)

logger = logging.getLogger(__name__)

_VALID_ACTIONS = {"list", "create", "describe", "add_member", "remove_member"}
_VALID_FILTERS = {"mine", "all"}
# Project roles come from Core: owner, admin (project manager), member (contributor), viewer.
_VALID_ROLES = PROJECT_ROLES
_ACTIONS_REQUIRING_PROJECT = {"create", "describe", "add_member", "remove_member"}
_ACTIONS_REQUIRING_USER = {"add_member", "remove_member"}


def _require_param(action: str, name: str, value: str | None) -> str:
    """Validate that a required parameter is present for the given action."""
    if not value or not value.strip():
        raise ToolError(
            f"action='{action}' requires a {name}. "
            f"Example: manage_project(action='{action}', {name}='...')"
        )
    return value.strip()


@mcp.tool(
    annotations={
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    }
)
async def manage_project(
    action: Annotated[
        str,
        Field(
            description=(
                "The operation to perform. One of: "
                "'list' (discover projects), "
                "'create' (new project), "
                "'describe' (project details + members), "
                "'add_member' (add user to project), "
                "'remove_member' (remove user from project)."
            ),
        ),
    ],
    project_name: Annotated[
        str | None,
        Field(
            description=(
                "Project identifier. Required for create, describe, "
                "add_member, remove_member."
            ),
        ),
    ] = None,
    description: Annotated[
        str | None,
        Field(
            description="Project description. Used with action='create'.",
        ),
    ] = None,
    invite_only: Annotated[
        bool,
        Field(
            description=(
                "Enrollment policy. Used with action='create'. "
                "False (default): anyone can join by writing a project-scoped "
                "memory. True: members must be added explicitly."
            ),
        ),
    ] = False,
    filter: Annotated[  # noqa: A002
        str,
        Field(
            description=(
                "Used with action='list'. "
                "'mine' (default): only your projects. "
                "'all': also shows open projects you could join."
            ),
        ),
    ] = "mine",
    user_id: Annotated[
        str | None,
        Field(
            description=(
                "Target user. Required for add_member and remove_member."
            ),
        ),
    ] = None,
    role: Annotated[
        str,
        Field(
            description=(
                "Role for the user. Used with action='add_member'. "
                "One of: 'member' (default, contributor), 'admin' (project manager), "
                "'viewer' (read only), 'owner' (only an owner grants it)."
            ),
        ),
    ] = "member",
    ctx: Context = None,
) -> dict[str, Any]:
    """Manage projects: list, create, describe, add/remove members.

    Projects organize memories by team or topic. Use action='list' to discover
    projects, 'create' to start a new one, 'describe' to see details and
    members, and 'add_member'/'remove_member' to manage membership.

    Open projects allow auto-enrollment when writing project-scoped memories.
    Invite-only projects require explicit add_member by an admin.
    """
    try:
        claims = get_claims_from_context()
    except AuthenticationError:
        raise ToolError(
            "No authenticated session found. Call register_session first, "
            "or provide a JWT in the Authorization header."
        ) from None

    if action not in _VALID_ACTIONS:
        raise ToolError(
            f"Invalid action '{action}'. Must be one of: "
            f"{', '.join(sorted(_VALID_ACTIONS))}."
        )

    if action in _ACTIONS_REQUIRING_PROJECT:
        project_name = _require_param(action, "project_name", project_name)

    if action in _ACTIONS_REQUIRING_USER:
        user_id = _require_param(action, "user_id", user_id)

    if action == "list" and filter not in _VALID_FILTERS:
        raise ToolError(
            f"Invalid filter value '{filter}'. Must be one of: mine, all."
        )

    if action == "add_member" and role not in _VALID_ROLES:
        raise ToolError(
            f"Invalid role '{role}'. Must be one of: {', '.join(_VALID_ROLES)}."
        )

    tenant = get_tenant_filter(claims)
    caller = claims["sub"]
    # Project mutations go through the same Core service as the dashboard.
    # memory:admin is this transport's half of the rule; Core rechecks the
    # caller's live owner or project-manager role before any change.
    actor = ActorContext.for_agent(caller, tenant, claims.get("scopes", []))
    admin_mutation = action in ("create", "add_member") or (action == "remove_member" and user_id != caller)
    if admin_mutation and not actor.administers:
        raise ToolError("Project administration requires memory:admin scope")

    gen = None
    try:
        session, gen = await get_db_session()

        if action == "list":
            return await _handle_list(session, tenant, caller, filter)
        elif action == "create":
            return await _handle_create(session, actor, project_name, description, invite_only)
        elif action == "describe":
            return await _handle_describe(session, tenant, caller, project_name)
        elif action == "add_member":
            return await _handle_add_member(session, actor, project_name, user_id, role)
        else:  # remove_member
            return await _handle_remove_member(session, actor, project_name, user_id)

    except ToolError:
        raise
    except Exception as exc:
        logger.error("manage_project(%s) failed: %s", action, exc, exc_info=True)
        raise ToolError(
            f"Failed to {action} project. See server logs for details."
        ) from exc
    finally:
        if gen is not None:
            await release_db_session(gen)


async def _handle_list(
    session: Any, tenant: str, caller: str, filter_mode: str,
) -> dict[str, Any]:
    projects = await list_projects_for_tenant(
        session,
        tenant_id=tenant,
        user_id=caller,
        include_all_open=(filter_mode == "all"),
    )
    return {"projects": projects, "total": len(projects)}


async def _handle_create(
    session: Any, actor: ActorContext, name: str, desc: str | None, invite_only: bool,
) -> dict[str, Any]:
    try:
        project = await project_governance.create_project(
            session, actor, name, description=desc, invite_only=invite_only,
        )
    except ProjectAlreadyExistsError:
        await session.rollback()
        raise ToolError(
            f"Project '{name}' already exists. "
            "Use action='describe' to see its details."
        ) from None

    await session.commit()
    enrollment_message = (
        "Invite-only: members must be added explicitly."
        if invite_only
        else "Open: anyone can join by writing a project-scoped memory."
    )
    return {
        "project": {
            "name": project.name,
            "description": project.description,
            "invite_only": project.invite_only,
            "created_by": project.created_by,
        },
        "message": f"Project '{name}' created. {enrollment_message}",
    }


async def _handle_describe(
    session: Any, tenant: str, caller: str, name: str,
) -> dict[str, Any]:
    project = await get_project(session, name)
    if project is None or project.tenant_id != tenant:
        raise ToolError(
            f"Project '{name}' not found. "
            "Use action='list' with filter='all' to see available projects."
        ) from None

    if await _get_membership(session, name, caller) is None:
        raise ToolError(f"You are not a member of project '{name}'.")

    members = await get_project_members(session, name)
    counts = await memory_counts(session, tenant, [name])

    return {
        "project": {
            "name": project.name,
            "description": project.description,
            "invite_only": project.invite_only,
            "created_at": project.created_at.isoformat() if project.created_at else None,
            "created_by": project.created_by,
            "memory_count": counts.get(name, 0),
        },
        "members": members,
        "total_members": len(members),
    }


def _governance_error(exc: Exception, project_name: str, target_user: str | None = None) -> ToolError:
    """Explain a refusal from project governance in agent terms."""
    if isinstance(exc, ProjectNotFoundError):
        return ToolError(
            f"Project '{project_name}' not found. "
            "Use action='list' with filter='all' to see available projects."
        )
    if isinstance(exc, ProjectAccessDeniedError):
        return ToolError(
            f"Only an owner or project admin of '{project_name}' can change its members; "
            "only an owner grants or removes ownership."
        )
    if isinstance(exc, MembershipNotFoundError):
        return ToolError(f"User '{target_user}' is not a member of project '{project_name}'.")
    if isinstance(exc, LastOwnerError):
        return ToolError(f"Cannot remove the last owner of project '{project_name}'. Make someone else owner first.")
    if isinstance(exc, LastAdminError):
        return ToolError(
            f"Cannot remove the last admin from project '{project_name}'. "
            "Promote another member to admin first."
        )
    if isinstance(exc, ProjectReadOnlyError):
        return ToolError(f"Project '{project_name}' is archived; unarchive it in the dashboard first.")
    return ToolError(str(exc))


_GOVERNANCE_ERRORS = (
    ProjectNotFoundError, ProjectAccessDeniedError, MembershipNotFoundError, LastOwnerError, LastAdminError,
    ProjectReadOnlyError, ProjectRoleError, ProjectStateError,
)


async def _handle_add_member(
    session: Any, actor: ActorContext, project_name: str, target_user: str, role: str,
) -> dict[str, Any]:
    try:
        was_added = await project_governance.add_member(session, actor, project_name, target_user, role)
    except _GOVERNANCE_ERRORS as exc:
        await session.rollback()
        raise _governance_error(exc, project_name, target_user) from None

    await session.commit()
    if was_added:
        return {
            "message": (
                f"User '{target_user}' added to project '{project_name}' "
                f"as {role}."
            ),
        }
    return {
        "message": (
            f"User '{target_user}' is already a member of project "
            f"'{project_name}'."
        ),
    }


async def _handle_remove_member(
    session: Any, actor: ActorContext, project_name: str, target_user: str,
) -> dict[str, Any]:
    # Self-removal needs no admin scope; removing someone else is checked in Core.
    try:
        await project_governance.remove_member(session, actor, project_name, target_user)
    except _GOVERNANCE_ERRORS as exc:
        await session.rollback()
        raise _governance_error(exc, project_name, target_user) from None

    await session.commit()
    return {
        "message": f"User '{target_user}' removed from project '{project_name}'.",
    }


async def _get_membership(
    session: Any, project_name: str, user_id: str,
) -> Any | None:
    """Fetch a specific membership row, or None."""
    return await project_queries.membership_row(session, project_name, user_id)
