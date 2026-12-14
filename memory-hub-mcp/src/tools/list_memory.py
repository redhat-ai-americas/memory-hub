"""Enumerate memories without semantic ranking.

Returns memories ordered by created_at DESC for deterministic pagination.
No embedding cost. RBAC enforcement is identical to search_memory.
"""

import logging
from typing import Annotated, Any

from fastmcp import Context
from fastmcp.exceptions import ToolError
from pydantic import Field
from src.core.app import mcp
from src.core.authz import (
    PROJECT_ISOLATION_ENABLED,
    ROLE_ISOLATION_ENABLED,
    AuthenticationError,
    build_authorized_scopes,
    get_claims_from_context,
    personal_owner_id,
    resolve_tenant,
)
from src.tools._deps import get_db_session, release_db_session

from memoryhub_core.models.schemas import MemoryNodeRead, MemoryScope
from memoryhub_core.services.campaign import get_campaigns_for_project
from memoryhub_core.services.exceptions import MembershipNotFoundError
from memoryhub_core.services.memory import list_memories
from memoryhub_core.services.project import (
    assert_project_membership,
    get_projects_for_user_in_tenant,
)
from memoryhub_core.services.role import get_roles_for_user

logger = logging.getLogger(__name__)

VALID_SCOPES = {s.value for s in MemoryScope}


@mcp.tool(
    annotations={
        "readOnlyHint": True,
        "idempotentHint": True,
        "openWorldHint": False,
    }
)
async def list_memory(
    scope: Annotated[
        str | None,
        Field(description=(
            "Filter to a specific scope: user, project, campaign, role, "
            "organizational, enterprise. Omit to list all accessible scopes."
        )),
    ] = None,
    project_id: Annotated[
        str | None,
        Field(description="Project identifier. Limits results to this project."),
    ] = None,
    max_results: Annotated[
        int,
        Field(
            description="Maximum results to return (1-200).",
            ge=1,
            le=200,
        ),
    ] = 100,
    cursor: Annotated[
        str | None,
        Field(description=(
            "Pagination cursor from a previous list response. "
            "Pass next_cursor to get the next page."
        )),
    ] = None,
    include_branches: Annotated[
        bool,
        Field(description="If true, include branch memories. Default false."),
    ] = False,
    current_only: Annotated[
        bool,
        Field(description="If true, only returns current versions."),
    ] = True,
    content_type: Annotated[
        str | None,
        Field(
            description=(
                "(Advanced) Filter by content type. 'knowledge' for facts and "
                "preferences, 'behavioral' for demonstrated patterns, "
                "'procedural' for directed-graph runbooks. Omit to list all types."
            ),
        ),
    ] = None,
    verbose: Annotated[
        bool,
        Field(
            description=(
                "Return full metadata per result. When False, returns only "
                "id + content, dramatically reducing token overhead. "
                "The unified memory() dispatcher defaults to False for agent callers."
            ),
        ),
    ] = True,
    tenant_id: Annotated[
        str | None,
        Field(
            description=(
                "Target tenant to list from. Omit to use the session's "
                "own tenant. Must be a tenant the caller is authorized for."
            ),
        ),
    ] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """List memories in a scope without semantic search.

    Returns memories ordered by creation time (newest first). No embedding
    cost. Use this for enumeration, cleanup, and admin tooling. For
    discovery by meaning, use search instead.
    """
    try:
        claims = get_claims_from_context()
    except AuthenticationError as exc:
        raise ToolError(str(exc)) from None

    tenant = resolve_tenant(claims, tenant_id)
    caller_id = personal_owner_id(claims)
    project_ids: set[str] | None = None
    campaign_ids: set[str] | None = None

    if project_id:
        session_c, gen_c = await get_db_session()
        try:
            await assert_project_membership(
                session_c, caller_id, project_id, tenant
            )
        except MembershipNotFoundError:
            raise ToolError("Not authorized for this project.") from None
        else:
            campaign_ids = await get_campaigns_for_project(
                session_c, project_id, tenant,
            )
            if PROJECT_ISOLATION_ENABLED:
                project_ids = {project_id}
        finally:
            await release_db_session(gen_c)

    elif PROJECT_ISOLATION_ENABLED:
        claims_memberships = claims.get("project_memberships", [])
        if claims_memberships:
            project_ids = set(claims_memberships)
        else:
            session_p, gen_p = await get_db_session()
            try:
                project_ids = await get_projects_for_user_in_tenant(
                    session_p, caller_id, tenant,
                )
            finally:
                await release_db_session(gen_p)

    effective_claims = claims
    if PROJECT_ISOLATION_ENABLED:
        effective_claims = {
            **claims,
            "project_memberships": sorted(project_ids or set()),
        }

    authorized = build_authorized_scopes(effective_claims)

    role_names: set[str] | None = None
    if ROLE_ISOLATION_ENABLED:
        session_r, gen_r = await get_db_session()
        try:
            role_names = await get_roles_for_user(
                session_r, caller_id, tenant, claims=claims,
            )
        finally:
            await release_db_session(gen_r)

    if scope is not None and scope not in VALID_SCOPES:
        raise ToolError(
            f"Invalid scope filter: '{scope}'. "
            f"Valid scopes: {', '.join(sorted(VALID_SCOPES))}."
        )

    list_owner_id = (
        None
        if (scope == "project" and project_ids) or claims.get("owner_agent_ids")
        else caller_id
    )

    session, gen = await get_db_session()
    try:
        results, next_cursor = await list_memories(
            session,
            tenant_id=tenant,
            scope=scope,
            owner_id=list_owner_id,
            max_results=max_results,
            cursor=cursor,
            current_only=current_only,
            authorized_scopes=authorized,
            campaign_ids=campaign_ids,
            project_ids=project_ids,
            role_names=role_names,
            content_type=content_type,
        )
    finally:
        await release_db_session(gen)

    formatted: list[dict[str, Any]] = []
    for item in results:
        if not include_branches and item.branch_type is not None:
            continue
        if verbose:
            entry = item.model_dump(mode="json")
            entry["result_type"] = "full" if isinstance(item, MemoryNodeRead) else "stub"
        else:
            entry = {"id": str(item.id)}
            if isinstance(item, MemoryNodeRead):
                entry["content"] = item.content
            else:
                entry["content"] = item.stub
        formatted.append(entry)

    return {
        "results": formatted,
        "count": len(formatted),
        "has_more": next_cursor is not None,
        "next_cursor": next_cursor,
    }
