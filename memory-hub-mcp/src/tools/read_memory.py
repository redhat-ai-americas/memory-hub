"""Retrieve a memory by ID, with optional version history."""

import logging
import uuid
from typing import Annotated, Any

from fastmcp import Context
from fastmcp.exceptions import ToolError
from pydantic import Field

from memoryhub_core.services.campaign import get_campaigns_for_project
from memoryhub_core.services.exceptions import MemoryNotFoundError
from memoryhub_core.services.memory import get_memory_history
from memoryhub_core.services.memory import read_memory as _read_memory
from memoryhub_core.services.project import get_projects_for_user
from memoryhub_core.services.role import get_roles_for_user
from src.core.app import mcp
from src.core.authz import (
    AuthenticationError,
    authorize_read,
    get_claims_from_context,
    personal_owner_id,
    resolve_tenant,
)
from src.tools._audit_helpers import record_audit_event
from src.tools._deps import get_db_session, get_s3_adapter, release_db_session

logger = logging.getLogger(__name__)


@mcp.tool(
    annotations={
        "readOnlyHint": True,
        "idempotentHint": True,
        "openWorldHint": False,
    }
)
async def read_memory(
    memory_id: Annotated[
        str,
        Field(description="The UUID of the memory to read."),
    ],
    include_versions: Annotated[
        bool,
        Field(
            description=(
                "If true, includes version history alongside the current content. "
                "Useful for understanding how a memory evolved. Supports pagination "
                "via history_offset and history_max_versions."
            ),
        ),
    ] = False,
    history_offset: Annotated[
        int,
        Field(
            description=(
                "Number of versions to skip from newest when include_versions is true. "
                "Use for pagination on long-lived memories."
            ),
            ge=0,
        ),
    ] = 0,
    history_max_versions: Annotated[
        int,
        Field(
            description=(
                "Maximum number of versions to return when include_versions is true (1-100)."
            ),
            ge=1,
            le=100,
        ),
    ] = 10,
    hydrate: Annotated[
        bool,
        Field(
            description=(
                "When true and the memory uses external (S3) storage, fetches "
                "the full content instead of the truncated prefix. Set to true "
                "when you need the complete content — for example, after finding "
                "a chunk via search and following parent_id to the full memory. "
                "Has no effect on inline memories."
            ),
        ),
    ] = False,
    project_id: Annotated[
        str | None,
        Field(
            description=(
                "Your project identifier. Required when the target memory has "
                "campaign scope — used to verify your project is enrolled in "
                "the campaign."
            ),
        ),
    ] = None,
    resolve_current: Annotated[
        bool,
        Field(
            description=(
                "When true and the requested memory is a superseded version "
                "(is_current=false), automatically resolve to the current "
                "version via logical_id and return that instead."
            ),
        ),
    ] = False,
    tenant_id: Annotated[
        str | None,
        Field(
            description=(
                "Target tenant to read from. Omit to use the session's "
                "own tenant. Must be a tenant the caller is authorized for."
            ),
        ),
    ] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Retrieve a memory by ID, with optional paginated version history.

    Returns the node with branch_count set to the number of direct child
    branches. Branch contents are not loaded inline -- to inspect them, use
    search_memory or follow up with read_memory on a specific child ID.

    Use include_versions=true to see how the memory evolved over time.
    Paginate version history with history_offset and history_max_versions
    for long-lived memories. You can pass any version ID (current or
    historical) — the full chain is traced regardless.
    """
    if ctx:
        await ctx.info(f"Reading memory {memory_id}")

    # Parse memory_id to UUID
    try:
        parsed_id = uuid.UUID(memory_id)
    except ValueError:
        raise ToolError(
            f"Invalid memory_id format: '{memory_id}'. Must be a valid UUID."
        ) from None

    session = None
    gen = None
    try:
        # Resolve caller identity BEFORE touching the DB so a cross-tenant
        # call filters at the SQL level rather than raising after a load.
        try:
            claims = get_claims_from_context()
        except AuthenticationError as exc:
            raise ToolError(str(exc)) from exc
        tenant = resolve_tenant(claims, tenant_id)

        session, gen = await get_db_session()

        node = await _read_memory(parsed_id, session, tenant_id=tenant)

        if resolve_current and not node.is_current:
            logical = getattr(node, "logical_id", None)
            if logical:
                from sqlalchemy import select

                from memoryhub_core.models.memory import MemoryNode

                current = (await session.execute(
                    select(MemoryNode).where(
                        MemoryNode.logical_id == logical,
                        MemoryNode.is_current.is_(True),
                        MemoryNode.tenant_id == tenant,
                    )
                )).scalar_one_or_none()
                if current is not None:
                    from memoryhub_core.services.memory import node_to_read
                    node = node_to_read(current, has_children=False, has_rationale=False)
                    parsed_id = current.id

        # Resolve campaign membership when accessing a campaign-scoped memory.
        campaign_ids: set[str] | None = None
        if node.scope == "campaign":
            if not project_id:
                raise ToolError(
                    "project_id is required when reading a campaign-scoped memory. "
                    "Set it to your project identifier so enrollment can be verified."
                )
            campaign_ids = await get_campaigns_for_project(session, project_id, tenant)

        # Resolve project membership for project-scoped memories.
        project_ids: set[str] | None = None
        if node.scope == "project":
            session_for_project, gen_for_project = await get_db_session()
            try:
                project_ids = await get_projects_for_user(
                    session_for_project, personal_owner_id(claims),
                )
            finally:
                await release_db_session(gen_for_project)

        # Resolve role assignments for role-scoped memories.
        role_names: set[str] | None = None
        if node.scope == "role":
            session_for_roles, gen_for_roles = await get_db_session()
            try:
                role_names = await get_roles_for_user(
                    session_for_roles, personal_owner_id(claims), tenant, claims=claims,
                )
            finally:
                await release_db_session(gen_for_roles)

        if not authorize_read(
            claims, node,
            campaign_ids=campaign_ids,
            project_ids=project_ids,
            role_names=role_names,
        ):
            await record_audit_event(
                event_type="memory.read",
                actor_id=claims["sub"],
                driver_id=claims["sub"],
                scope=node.scope,
                owner_id=node.owner_id,
                memory_id=memory_id,
                decision="denied",
                tenant_id=tenant,
                session=session,  # Session available - will use DB + stub
            )
            raise ToolError(f"Not authorized to read memory {memory_id}.")

        await record_audit_event(
            event_type="memory.read",
            actor_id=claims["sub"],
            driver_id=claims["sub"],
            scope=node.scope,
            owner_id=node.owner_id,
            memory_id=memory_id,
            decision="allowed",
            tenant_id=tenant,
            session=session,  # Session available - will use DB + stub
        )

        result = node.model_dump(mode="json")

        # Taint metadata for untrusted/mixed upstream content (#563)
        trust = getattr(node, "upstream_trust_level", "trusted")
        if trust in ("untrusted", "mixed"):
            result["taint"] = {
                "tainted": True,
                "sources": [getattr(node, "source", "agent")],
            }

        # Hydrate S3 content when requested
        if hydrate and node.storage_type == "s3" and node.content_ref:
            s3 = get_s3_adapter()
            if s3 is not None:
                full_content = await s3.get_content(node.content_ref)
                result["content"] = full_content
                result["hydrated"] = True
            else:
                result["hydrated"] = False
                result["storage_hint"] = (
                    "S3 storage is not configured on this server. "
                    "The truncated prefix is all that is available."
                )
        elif node.storage_type == "s3":
            result["hydrated"] = False
            result["storage_hint"] = (
                "This memory's content is truncated (prefix only). "
                "Call read_memory with hydrate=true to fetch the full "
                "content from storage."
            )

        if include_versions:
            # get_memory_history returns a dict with a "versions" list plus
            # pagination metadata; embed both so callers see total_versions
            # and has_more without a follow-up call.
            history = await get_memory_history(
                parsed_id, session,
                tenant_id=tenant,
                max_versions=history_max_versions,
                offset=history_offset,
            )
            result["version_history"] = {
                "versions": [v.model_dump(mode="json") for v in history["versions"]],
                "total_versions": history["total_versions"],
                "has_more": history["has_more"],
                "offset": history["offset"],
            }

        return result

    except ToolError:
        raise
    except MemoryNotFoundError:
        raise ToolError(
            f"Memory {memory_id} not found. It may have been deleted, "
            "or you may not have access to this memory's scope."
        ) from None
    except Exception as exc:
        logger.error("Failed to read memory %s: %s", memory_id, exc, exc_info=True)
        raise ToolError(
            f"Failed to read memory {memory_id}. See server logs for details."
        ) from exc
    finally:
        if gen is not None:
            await release_db_session(gen)
