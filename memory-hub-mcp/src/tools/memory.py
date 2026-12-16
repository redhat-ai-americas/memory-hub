"""Unified memory tool with action dispatch (#201).

Consolidates all non-auth tools into a single ``memory`` tool with
20 actions. Each action delegates to the existing tool function, so
business logic is not duplicated. See planning/mcp-single-tool-schema.md
for the design rationale.
"""

import logging
from typing import Annotated, Any

from fastmcp import Context
from fastmcp.exceptions import ToolError
from pydantic import Field
from src.core.app import mcp

logger = logging.getLogger(__name__)

_VALID_ACTIONS = frozenset({
    # Read path
    "search", "read", "list", "similar", "relationships", "guidance",
    "status", "focus_history", "list_projects", "describe_project",
    "reconstruct",
    # Write path
    "write", "update", "delete", "set_focus", "relate",
    "report", "resolve", "set_rule",
    "create_project", "add_member", "remove_member", "promote",
    "graduate", "checkpoint",
    # Admin actions
    "backfill_entities",
    # Entity management
    "list_entities", "merge_entities", "rename_entity",
})

# Per-action option keys accepted for forwarding.
_SEARCH_OPTS = frozenset({
    "max_results", "focus", "session_focus_weight", "domains",
    "domain_boost_weight", "include_branches", "mode",
    "max_response_tokens", "raw_results", "weight_threshold",
    "current_only", "owner_id", "graph_depth",
    "graph_relationship_types", "graph_boost_weight", "entities",
    "content_type", "verbose", "temporal_status", "disabled_signals",
    "tenant_id", "content_mode", "return_chunks", "retrieval_unit",
    "source", "exclude_source", "current_step_id", "max_hops",
})
_GUIDANCE_OPTS = frozenset({"max_hops"})
_LIST_OPTS = frozenset({
    "max_results", "cursor", "include_branches", "current_only",
    "content_type", "verbose", "tenant_id",
})
_READ_OPTS = frozenset({
    "include_versions", "history_offset", "history_max_versions", "hydrate",
    "tenant_id", "resolve_current",
})
_SIMILAR_OPTS = frozenset({"threshold", "max_results", "offset"})
_RELATIONSHIPS_OPTS = frozenset({
    "relationship_type", "direction", "include_provenance", "as_of",
})
_FOCUS_HISTORY_OPTS = frozenset({"start_date", "end_date"})
_LIST_PROJECTS_OPTS = frozenset({"filter"})
_RECONSTRUCT_OPTS = frozenset({"owner_id"})
_WRITE_OPTS = frozenset({
    "weight", "parent_id", "branch_type", "metadata", "domains",
    "project_description", "force", "owner_id", "content_type",
    "driver_id", "relevant_until", "tenant_id",
    "chunk_target_tokens", "chunk_overlap_tokens", "extract_facts",
    "upstream_trust_level",
})
# upstream_trust_level is deliberately absent: trust is set once at write time
# and inherited by later versions. Letting a caller edit it after the fact
# would be a laundering path straight through the feature this field exists
# to provide.
_UPDATE_OPTS = frozenset({"weight", "metadata", "domains", "driver_id"})
_SET_RULE_OPTS = frozenset({
    "name", "tier", "action_type", "config", "scope_filter",
    "enabled", "priority",
})
_PROMOTE_OPTS = frozenset({"target_scope", "target_scope_id"})
_GRADUATE_OPTS = frozenset({"evidence", "reviewer_note"})
_CHECKPOINT_OPTS = frozenset({"workflow_name", "state", "scope", "scope_id"})
_BACKFILL_OPTS = frozenset({"limit", "include_failed"})
_LIST_ENTITIES_OPTS = frozenset({"entity_type", "limit", "offset", "owner_id"})
_MERGE_ENTITIES_OPTS = frozenset({"source_id", "target_id"})
_RENAME_ENTITY_OPTS = frozenset({"new_name"})


def _require(action: str, name: str, value: Any) -> Any:
    """Validate that a required top-level parameter is present."""
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ToolError(
            f"action='{action}' requires '{name}'. "
            f"Example: memory(action='{action}', {name}='...')"
        )
    return value


def _opt_require(action: str, name: str, opts: dict) -> Any:
    """Validate that a required option key is present."""
    value = opts.get(name)
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ToolError(
            f"action='{action}' requires '{name}' in options. "
            f"Example: memory(action='{action}', options={{'{name}': '...'}})"
        )
    return value


def _forward(opts: dict, valid_keys: frozenset) -> dict:
    """Extract only the option keys matching the valid set."""
    return {k: v for k, v in opts.items() if k in valid_keys}


@mcp.tool(
    annotations={
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    }
)
async def memory(
    action: Annotated[
        str,
        Field(description=(
            "The operation to perform. See action reference in docstring."
        )),
    ],
    memory_id: Annotated[
        str | None,
        Field(description=(
            "UUID of target memory. "
            "Required for: read, update, delete, similar, relationships, guidance, report."
        )),
    ] = None,
    query: Annotated[
        str | None,
        Field(description=(
            "Natural language search text. Required for: search. "
            "When options.current_step_id is set, the text is still required "
            "but the server ignores it and returns localized guidance."
        )),
    ] = None,
    content: Annotated[
        str | None,
        Field(description=(
            "Memory text. Required for: write. Optional for: update."
        )),
    ] = None,
    scope: Annotated[
        str | None,
        Field(description=(
            "Scope: user, project, campaign, role, organizational, enterprise. "
            "Required for: write. Optional filter for: search."
        )),
    ] = None,
    project_id: Annotated[
        str | None,
        Field(description=(
            "Project identifier. Required for: write (project/campaign scope), "
            "set_focus, focus_history, describe_project, add_member, remove_member."
        )),
    ] = None,
    options: Annotated[
        dict[str, Any] | None,
        Field(description=(
            "Action-specific parameters. See reference table in docstring."
        )),
    ] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """All-in-one memory operations. Call register_session(api_key=...) first.

    Read actions:
      search(query, [scope, project_id, options: max_results, focus, domains, ...])
        Semantic search. Returns cache-optimized stable ordering by default.
        options.current_step_id switches to localized procedural guidance for
        that step and ignores the query (response query_ignored: true).
        Without current_step_id, content_type="procedural" stays a ranked list.
      guidance(memory_id, [project_id, options: max_hops])
        Localized guidance for one current procedural step, plus the
        neighborhood the generator saw. memory_id is the step, not a root.
        max_hops defaults to 2 (cap 5). Same service path as search with
        current_step_id.
      list([scope, project_id, options: max_results, cursor, include_branches])
        Enumerate memories without semantic ranking. Ordered by creation time.
      read(memory_id, [project_id, options: include_versions, hydrate, resolve_current])
        Retrieve memory by UUID with optional version history.
        Set resolve_current=true to follow a superseded version to its current head.
      similar(memory_id, [project_id, options: threshold, max_results])
        Near-duplicate detection by cosine similarity.
      relationships(memory_id, [project_id, options: direction, include_provenance])
        Query graph edges for a memory node.
      reconstruct([options: owner_id])
        Retrieve behavioral memories sorted by weight desc. Convenience alias
        for search(content_type="behavioral") with weight-based ordering.
      status()
        Session identity, scopes, project memberships.
      focus_history(project_id, [options: start_date, end_date])
        Focus declaration histogram for a project.
      list_projects([options: filter])
        List your projects or all open ones.
      describe_project(project_id)
        Project detail with members.

    Write actions:
      write(content, [scope, project_id, options: weight, parent_id, branch_type, ...])
        Create memory node or branch. scope defaults to "user" if omitted.
      update(memory_id, [content, options: weight, metadata, domains])
        New version with a **new UUID**; old version preserved with is_current=false.
        Graph edges are automatically re-pointed to the new version.
        The stable logical_id is inherited across all versions.
      delete(memory_id, [project_id])
        Soft-delete with cascade.
      set_focus(project_id, options: {focus})
        Declare session focus for retrieval bias.
      relate(options: {source_id, target_id, relationship_type})
        Create directed graph edge between memories.
        Valid types: derived_from, supersedes, conflicts_with, related_to,
        precedes, requires, alternative_to.
        (mentions is system-managed by entity extraction, not user-creatable.)
        derived_from is used by trace_provenance; conflicts_with feeds contradiction detection.
        precedes/requires/alternative_to encode procedural-graph topology (#552).
      report(memory_id, options: {observed_behavior})
        Flag contradiction against a stored memory.
      resolve(options: {contradiction_id, resolution_action})
        Close contradiction: accept_new|keep_old|mark_both_invalid|manual_merge.
      set_rule(options: {name}, [options: tier, action_type, config])
        Create/update curation rule.
      create_project(project_id -or- options: {project_name})
        Create a new project.
      add_member(project_id, options: {user_id})
        Add user to project.
      remove_member(project_id, options: {user_id})
        Remove user from project.
      promote(memory_id, options: {target_scope}, [options: target_scope_id])
        Promote memory to broader scope. Creates new memory linked via derived_from.
      graduate(memory_id, [options: evidence, reviewer_note])
        Graduate experiential memory to knowledge. Creates new knowledge node linked via derived_from.
      checkpoint(options: {workflow_name}, [options: state, scope, scope_id])
        Durable key-value state for recurring agents. Upsert when state provided,
        read when only workflow_name given.

    Entity management:
      list_entities([options: entity_type, limit, offset, owner_id])
        Enumerate extracted entities with MENTIONS relationship counts. Ordered
        by mentions_count desc. Filter by entity_type (person, object, location,
        event, organization).
      merge_entities(options: {source_id, target_id})
        Merge source entity into target. Reassigns MENTIONS relationships, merges
        aliases, soft-deletes source. Use when deduplication missed a duplicate.
      rename_entity(memory_id, options: {new_name})
        Rename an entity's canonical name. Old name preserved as alias. Fails if
        new name collides with existing entity; use merge_entities instead.

    Admin actions:
      backfill_entities([options: limit, include_failed])
        Run entity extraction on memories without extraction_status. Processes up to
        `limit` memories (default: 50). Set `include_failed=true` to retry previously
        failed extractions. Returns summary of processed, succeeded, failed, and
        total entities created.

    Params in () are top-level. {braces} in options = required for that action.
    """
    if action not in _VALID_ACTIONS:
        raise ToolError(
            f"Invalid action '{action}'. Must be one of: "
            f"{', '.join(sorted(_VALID_ACTIONS))}."
        )

    opts = options or {}

    # --- Read path ---
    if action == "search":
        return await _dispatch_search(query, scope, project_id, opts, ctx)
    if action == "list":
        return await _dispatch_list(scope, project_id, opts, ctx)
    if action == "read":
        return await _dispatch_read(memory_id, project_id, opts, ctx)
    if action == "similar":
        return await _dispatch_similar(memory_id, project_id, opts, ctx)
    if action == "relationships":
        return await _dispatch_relationships(memory_id, project_id, opts, ctx)
    if action == "guidance":
        return await _dispatch_guidance(memory_id, project_id, opts, ctx)
    if action == "reconstruct":
        return await _dispatch_reconstruct(scope, project_id, opts, ctx)
    if action == "status":
        return await _dispatch_status(ctx)
    if action == "focus_history":
        return await _dispatch_focus_history(project_id, opts, ctx)
    if action == "list_projects":
        return await _dispatch_list_projects(opts, ctx)
    if action == "describe_project":
        return await _dispatch_describe_project(project_id, ctx)

    # --- Write path ---
    if action == "write":
        return await _dispatch_write(content, scope, project_id, opts, ctx)
    if action == "update":
        return await _dispatch_update(memory_id, content, project_id, opts, ctx)
    if action == "delete":
        return await _dispatch_delete(memory_id, project_id, opts, ctx)
    if action == "set_focus":
        return await _dispatch_set_focus(project_id, opts, ctx)
    if action == "relate":
        return await _dispatch_relate(project_id, opts, ctx)
    if action == "report":
        return await _dispatch_report(memory_id, project_id, opts, ctx)
    if action == "resolve":
        return await _dispatch_resolve(opts, ctx)
    if action == "set_rule":
        return await _dispatch_set_rule(opts, ctx)
    if action == "create_project":
        return await _dispatch_create_project(project_id, opts, ctx)
    if action == "add_member":
        return await _dispatch_add_member(project_id, opts, ctx)
    if action == "remove_member":
        return await _dispatch_remove_member(project_id, opts, ctx)
    if action == "promote":
        return await _dispatch_promote(memory_id, project_id, opts, ctx)
    if action == "graduate":
        return await _dispatch_graduate(memory_id, project_id, opts, ctx)
    if action == "backfill_entities":
        return await _dispatch_backfill_entities(opts, ctx)

    # --- Entity management ---
    if action == "list_entities":
        return await _dispatch_list_entities(opts, ctx)
    if action == "merge_entities":
        return await _dispatch_merge_entities(opts, ctx)
    if action == "rename_entity":
        return await _dispatch_rename_entity(memory_id, opts, ctx)

    # checkpoint (last remaining action)
    return await _dispatch_checkpoint(opts, ctx)


# ── Read-path dispatchers ──────────────────────────────────────────────────

async def _dispatch_search(query, scope, project_id, opts, ctx):
    from src.tools.search_memory import search_memory
    _require("search", "query", query)
    kwargs = _forward(opts, _SEARCH_OPTS)
    # Compact by default at the dispatcher level -- agents get minimal
    # token overhead unless they explicitly request verbose=True.
    kwargs.setdefault("verbose", False)
    return await search_memory(
        query=query, scope=scope, project_id=project_id, ctx=ctx,
        **kwargs,
    )


async def _dispatch_list(scope, project_id, opts, ctx):
    from src.tools.list_memory import list_memory
    kwargs = _forward(opts, _LIST_OPTS)
    # Compact by default at the dispatcher level.
    kwargs.setdefault("verbose", False)
    return await list_memory(
        scope=scope, project_id=project_id, ctx=ctx,
        **kwargs,
    )


async def _dispatch_read(memory_id, project_id, opts, ctx):
    from src.tools.read_memory import read_memory
    _require("read", "memory_id", memory_id)
    return await read_memory(
        memory_id=memory_id, project_id=project_id, ctx=ctx,
        **_forward(opts, _READ_OPTS),
    )


async def _dispatch_similar(memory_id, project_id, opts, ctx):
    from src.tools.manage_graph import manage_graph
    _require("similar", "memory_id", memory_id)
    return await manage_graph(
        action="get_similar", memory_id=memory_id,
        project_id=project_id, ctx=ctx,
        **_forward(opts, _SIMILAR_OPTS),
    )


async def _dispatch_guidance(memory_id, project_id, opts, ctx):
    from src.tools.manage_graph import manage_graph
    _require("guidance", "memory_id", memory_id)
    return await manage_graph(
        action="get_guidance", node_id=memory_id,
        project_id=project_id, ctx=ctx,
        **_forward(opts, _GUIDANCE_OPTS),
    )


async def _dispatch_relationships(memory_id, project_id, opts, ctx):
    from src.tools.manage_graph import manage_graph
    _require("relationships", "memory_id", memory_id)
    # Design normalizes node_id → memory_id; map back for manage_graph.
    return await manage_graph(
        action="get_relationships", node_id=memory_id,
        project_id=project_id, ctx=ctx,
        **_forward(opts, _RELATIONSHIPS_OPTS),
    )


async def _dispatch_status(ctx):
    from src.tools.manage_session import manage_session
    return await manage_session(action="status", ctx=ctx)


async def _dispatch_focus_history(project_id, opts, ctx):
    from src.tools.manage_session import manage_session
    _require("focus_history", "project_id", project_id)
    # Design normalizes project → project_id; map back for manage_session.
    return await manage_session(
        action="focus_history", project=project_id, ctx=ctx,
        **_forward(opts, _FOCUS_HISTORY_OPTS),
    )


async def _dispatch_list_projects(opts, ctx):
    from src.tools.manage_project import manage_project
    return await manage_project(action="list", ctx=ctx,
                                **_forward(opts, _LIST_PROJECTS_OPTS))


async def _dispatch_describe_project(project_id, ctx):
    from src.tools.manage_project import manage_project
    _require("describe_project", "project_id", project_id)
    # Design normalizes project_name → project_id; map back.
    return await manage_project(
        action="describe", project_name=project_id, ctx=ctx,
    )


async def _dispatch_reconstruct(scope, project_id, opts, ctx):
    from src.tools.search_memory import search_memory
    # Reconstruct is essentially search(content_type="behavioral") with
    # weight-based ordering (raw_results=True) for behavioral pattern replay.
    search_opts = _forward(opts, _RECONSTRUCT_OPTS)
    search_opts["content_type"] = "behavioral"
    search_opts["raw_results"] = True
    # Compact by default at the dispatcher level.
    search_opts.setdefault("verbose", False)
    # Default query for reconstruct: broad semantic search for all behavioral
    # memories. Callers can provide a more specific query via the search action
    # if they want to filter behavioral memories by topic.
    return await search_memory(
        query="successful approaches and demonstrated patterns",
        scope=scope,
        project_id=project_id,
        ctx=ctx,
        **search_opts,
    )


# ── Write-path dispatchers ─────────────────────────────────────────────────

async def _dispatch_write(content, scope, project_id, opts, ctx):
    from src.tools.write_memory import write_memory
    _require("write", "content", content)
    # scope defaults to "user" if not provided (most agent writes are user-scoped)
    scope = scope or "user"
    return await write_memory(
        content=content, scope=scope, project_id=project_id, ctx=ctx,
        **_forward(opts, _WRITE_OPTS),
    )


async def _dispatch_update(memory_id, content, project_id, opts, ctx):
    from src.tools.update_memory import update_memory
    _require("update", "memory_id", memory_id)
    kwargs = _forward(opts, _UPDATE_OPTS)
    if content is not None:
        kwargs["content"] = content
    return await update_memory(
        memory_id=memory_id, project_id=project_id, ctx=ctx, **kwargs,
    )


async def _dispatch_delete(memory_id, project_id, opts, ctx):
    from src.tools.delete_memory import delete_memory
    _require("delete", "memory_id", memory_id)
    return await delete_memory(
        memory_id=memory_id, project_id=project_id,
        driver_id=opts.get("driver_id"), ctx=ctx,
    )


async def _dispatch_set_focus(project_id, opts, ctx):
    from src.tools.manage_session import manage_session
    _require("set_focus", "project_id", project_id)
    _opt_require("set_focus", "focus", opts)
    return await manage_session(
        action="set_focus", focus=opts["focus"], project=project_id, ctx=ctx,
    )


async def _dispatch_relate(project_id, opts, ctx):
    from src.tools.manage_graph import manage_graph
    _opt_require("relate", "source_id", opts)
    _opt_require("relate", "target_id", opts)
    _opt_require("relate", "relationship_type", opts)
    return await manage_graph(
        action="create_relationship",
        source_id=opts["source_id"],
        target_id=opts["target_id"],
        relationship_type=opts["relationship_type"],
        metadata=opts.get("metadata"),
        project_id=project_id,
        ctx=ctx,
    )


async def _dispatch_report(memory_id, project_id, opts, ctx):
    from src.tools.manage_curation import manage_curation
    _require("report", "memory_id", memory_id)
    _opt_require("report", "observed_behavior", opts)
    return await manage_curation(
        action="report_contradiction",
        memory_id=memory_id,
        observed_behavior=opts["observed_behavior"],
        confidence=opts.get("confidence", 0.7),
        project_id=project_id,
        ctx=ctx,
    )


async def _dispatch_resolve(opts, ctx):
    from src.tools.manage_curation import manage_curation
    _opt_require("resolve", "contradiction_id", opts)
    _opt_require("resolve", "resolution_action", opts)
    return await manage_curation(
        action="resolve_contradiction",
        contradiction_id=opts["contradiction_id"],
        resolution_action=opts["resolution_action"],
        resolution_note=opts.get("resolution_note"),
        ctx=ctx,
    )


async def _dispatch_set_rule(opts, ctx):
    from src.tools.manage_curation import manage_curation
    _opt_require("set_rule", "name", opts)
    return await manage_curation(
        action="set_rule", ctx=ctx,
        **_forward(opts, _SET_RULE_OPTS),
    )


async def _dispatch_create_project(project_id, opts, ctx):
    from src.tools.manage_project import manage_project
    # Accept project_id as the project name for consistency with
    # describe_project, add_member, remove_member. options.project_name
    # takes precedence if both are set.
    project_name = opts.get("project_name") or project_id
    if not project_name or (isinstance(project_name, str) and not project_name.strip()):
        raise ToolError(
            "action='create_project' requires project_id or options.project_name. "
            "Example: memory(action='create_project', project_id='new-proj')"
        )
    kwargs = {}
    if "description" in opts:
        kwargs["description"] = opts["description"]
    if "invite_only" in opts:
        kwargs["invite_only"] = opts["invite_only"]
    return await manage_project(
        action="create", project_name=project_name, ctx=ctx,
        **kwargs,
    )


async def _dispatch_add_member(project_id, opts, ctx):
    from src.tools.manage_project import manage_project
    _require("add_member", "project_id", project_id)
    _opt_require("add_member", "user_id", opts)
    kwargs = {}
    if "role" in opts:
        kwargs["role"] = opts["role"]
    return await manage_project(
        action="add_member", project_name=project_id,
        user_id=opts["user_id"], ctx=ctx, **kwargs,
    )


async def _dispatch_remove_member(project_id, opts, ctx):
    from src.tools.manage_project import manage_project
    _require("remove_member", "project_id", project_id)
    _opt_require("remove_member", "user_id", opts)
    return await manage_project(
        action="remove_member", project_name=project_id,
        user_id=opts["user_id"], ctx=ctx,
    )


async def _dispatch_checkpoint(opts, ctx):
    """Dispatch checkpoint action (read or upsert)."""
    from types import SimpleNamespace

    from src.core.authz import authorize_read, authorize_write, get_claims_from_context, get_tenant_filter
    from src.tools._deps import get_db_session, get_embedding_service, release_db_session

    from memoryhub_core.services.checkpoint import read_checkpoint, upsert_checkpoint
    from memoryhub_core.exceptions import ProjectQuotaExceededError
    from memoryhub_core.services.project import get_projects_for_user_in_tenant
    from memoryhub_core.services.role import get_roles_for_user

    _opt_require("checkpoint", "workflow_name", opts)
    workflow_name = opts["workflow_name"]
    state = opts.get("state")
    scope = opts.get("scope", "user")
    scope_id = opts.get("scope_id")

    claims = get_claims_from_context()
    tenant_id = get_tenant_filter(claims)
    owner_id = claims["sub"]

    session, gen = await get_db_session()
    try:
        if scope not in {"user", "project", "campaign", "role", "organizational", "enterprise"}:
            raise ToolError("Invalid checkpoint scope.")
        if scope in {"project", "role"} and not scope_id:
            raise ToolError("scope_id is required for project or role checkpoints.")
        if scope == "user" and scope_id is not None:
            raise ToolError("User checkpoints cannot specify scope_id.")
        project_ids = (
            await get_projects_for_user_in_tenant(session, owner_id, tenant_id)
            if scope == "project" else None
        )
        role_names = (
            await get_roles_for_user(session, owner_id, tenant_id, claims=claims)
            if scope == "role" else None
        )
        target = SimpleNamespace(
            scope=scope, scope_id=scope_id, owner_id=owner_id, tenant_id=tenant_id,
        )
        if state is not None:
            if scope == "project":
                from src.tools._object_access import project_write_allowed

                if not await project_write_allowed(session, claims, scope_id):
                    raise ToolError(f"Project '{scope_id}' is archived or read-only for this identity.")
            if not authorize_write(
                claims, scope, owner_id, tenant_id,
                scope_id=scope_id, project_ids=project_ids, role_names=role_names,
            ):
                raise ToolError("Not authorized to write a checkpoint in this scope.")
            embedding_service = get_embedding_service()
            try:
                memory, created = await upsert_checkpoint(
                    workflow_name=workflow_name,
                    state=state,
                    session=session,
                    embedding_service=embedding_service,
                    tenant_id=tenant_id,
                    owner_id=owner_id,
                    scope=scope,
                    scope_id=scope_id,
                )
            except ProjectQuotaExceededError as exc:
                raise ToolError(str(exc)) from None
            return {
                "workflow_name": workflow_name,
                "state": memory.metadata,
                "created": created,
                "memory_id": str(memory.id),
            }

        if not authorize_read(
            claims, target, project_ids=project_ids, role_names=role_names,
        ):
            raise ToolError("Not authorized to read a checkpoint in this scope.")
        checkpoint_state = await read_checkpoint(
            workflow_name=workflow_name,
            session=session,
            tenant_id=tenant_id,
            owner_id=owner_id,
            scope=scope,
            scope_id=scope_id,
        )
        return {
            "workflow_name": workflow_name,
            "state": checkpoint_state,
        }
    finally:
        await release_db_session(gen)


async def _dispatch_promote(memory_id, project_id, opts, ctx):
    """Dispatch promote action to service layer."""
    import uuid as uuid_module

    from src.core.authz import get_claims_from_context, get_tenant_filter
    from src.tools._deps import get_db_session, get_embedding_service, get_s3_adapter, release_db_session
    from src.tools._object_access import project_write_allowed

    from memoryhub_core.exceptions import ProjectQuotaExceededError
    from memoryhub_core.services.promotion import promote_memory

    _require("promote", "memory_id", memory_id)
    _opt_require("promote", "target_scope", opts)

    claims = get_claims_from_context()
    if "memory:admin" not in claims.get("scopes", []):
        raise ToolError("Direct promotion requires a technical memory:admin scope")
    tenant_id = get_tenant_filter(claims)
    promoted_by = claims["sub"]

    session, gen = await get_db_session()
    try:
        target_scope = opts["target_scope"]
        target_scope_id = opts.get("target_scope_id")
        if target_scope == "project":
            if not target_scope_id:
                raise ToolError("target_scope_id is required when promoting to project scope.")
            if not await project_write_allowed(session, claims, target_scope_id):
                raise ToolError(f"Project '{target_scope_id}' is archived or read-only for this identity.")
        embedding_service = get_embedding_service()
        promoted = await promote_memory(
            memory_id=uuid_module.UUID(memory_id),
            target_scope=target_scope,
            session=session,
            embedding_service=embedding_service,
            tenant_id=tenant_id,
            promoted_by=promoted_by,
            target_scope_id=target_scope_id,
            project_id=project_id,
            s3_adapter=get_s3_adapter(),
        )
        return {
            "promoted_memory": {
                "id": str(promoted.id),
                "scope": promoted.scope,
                "scope_id": promoted.scope_id,
                "content": promoted.content,
                "weight": promoted.weight,
                "metadata": promoted.metadata,
                "created_at": promoted.created_at.isoformat(),
            },
            "message": (
                f"Memory promoted from "
                f"'{promoted.metadata.get('promoted_from', {}).get('source_id', 'unknown')}' "
                f"to {promoted.scope} scope"
            ),
        }
    except ProjectQuotaExceededError as exc:
        raise ToolError(str(exc)) from None
    finally:
        await release_db_session(gen)


async def _dispatch_graduate(memory_id, project_id, opts, ctx):
    """Dispatch graduate action to service layer."""
    import uuid as uuid_module

    from src.core.authz import get_claims_from_context, get_tenant_filter
    from src.tools._deps import get_db_session, get_embedding_service, release_db_session
    from src.tools._object_access import memory_object_access

    from memoryhub_core.services.exceptions import MemoryNotFoundError
    from memoryhub_core.exceptions import ProjectQuotaExceededError
    from memoryhub_core.services.graduation import graduate_memory
    from memoryhub_core.services.memory import read_memory as read_memory_service

    _require("graduate", "memory_id", memory_id)

    claims = get_claims_from_context()
    tenant_id = get_tenant_filter(claims)
    graduated_by = claims["sub"]

    session, gen = await get_db_session()
    try:
        try:
            source = await read_memory_service(uuid_module.UUID(memory_id), session, tenant_id=tenant_id)
        except (MemoryNotFoundError, ValueError):
            raise ToolError("Source memory not found or inaccessible.") from None
        can_read, can_write = await memory_object_access(session, claims, source, project_id)
        if not (can_read and can_write):
            raise ToolError("Not authorized to graduate this source memory into its scope.")
        embedding_service = get_embedding_service()
        graduated = await graduate_memory(
            memory_id=uuid_module.UUID(memory_id),
            session=session,
            embedding_service=embedding_service,
            tenant_id=tenant_id,
            graduated_by=graduated_by,
            evidence=opts.get("evidence"),
            reviewer_note=opts.get("reviewer_note"),
            project_id=project_id,
        )
        return {
            "graduated_memory": {
                "id": str(graduated.id),
                "scope": graduated.scope,
                "scope_id": graduated.scope_id,
                "content": graduated.content,
                "content_type": graduated.content_type,
                "weight": graduated.weight,
                "metadata": graduated.metadata,
                "created_at": graduated.created_at.isoformat(),
            },
            "message": "Memory graduated from experiential to knowledge",
        }
    except ProjectQuotaExceededError as exc:
        raise ToolError(str(exc)) from None
    finally:
        await release_db_session(gen)


async def _dispatch_backfill_entities(opts, ctx):
    """Dispatch backfill_entities admin action."""
    from src.tools.backfill_entities import backfill_entities
    kwargs = _forward(opts, _BACKFILL_OPTS)
    if "limit" in kwargs:
        kwargs["limit"] = int(kwargs["limit"])
    if "include_failed" in kwargs:
        kwargs["include_failed"] = bool(kwargs["include_failed"])
    return await backfill_entities(**kwargs)


# ── Entity management dispatchers ────────────────────────────────────────────

async def _dispatch_list_entities(opts, ctx):
    """Dispatch list_entities action."""
    from src.core.authz import get_claims_from_context, get_tenant_filter
    from src.tools._deps import get_db_session, release_db_session

    from memoryhub_core.services.entity import list_entities

    claims = get_claims_from_context()
    tenant_id = get_tenant_filter(claims)
    owner_id = opts.get("owner_id") or claims["sub"]
    if owner_id != claims["sub"]:
        raise ToolError("Cannot list another identity's entities")

    kwargs = {}
    if "entity_type" in opts:
        kwargs["entity_type"] = opts["entity_type"]
    if "limit" in opts:
        kwargs["limit"] = int(opts["limit"])
    if "offset" in opts:
        kwargs["offset"] = int(opts["offset"])

    session, gen = await get_db_session()
    try:
        return await list_entities(
            session,
            tenant_id=tenant_id,
            owner_id=owner_id,
            **kwargs,
        )
    finally:
        await release_db_session(gen)


async def _dispatch_merge_entities(opts, ctx):
    """Dispatch merge_entities action."""
    import uuid as uuid_module

    from src.core.authz import get_claims_from_context, get_tenant_filter
    from src.tools._deps import get_db_session, get_embedding_service, release_db_session

    from memoryhub_core.services.entity import merge_entities

    _opt_require("merge_entities", "source_id", opts)
    _opt_require("merge_entities", "target_id", opts)

    claims = get_claims_from_context()
    tenant_id = get_tenant_filter(claims)
    owner_id = claims["sub"]

    session, gen = await get_db_session()
    try:
        embedding_service = get_embedding_service()
        return await merge_entities(
            source_id=uuid_module.UUID(opts["source_id"]),
            target_id=uuid_module.UUID(opts["target_id"]),
            session=session,
            embedding_service=embedding_service,
            tenant_id=tenant_id,
            owner_id=owner_id,
        )
    finally:
        await release_db_session(gen)


async def _dispatch_rename_entity(memory_id, opts, ctx):
    """Dispatch rename_entity action."""
    import uuid as uuid_module

    from src.core.authz import get_claims_from_context, get_tenant_filter
    from src.tools._deps import get_db_session, get_embedding_service, release_db_session

    from memoryhub_core.services.entity import rename_entity

    _require("rename_entity", "memory_id", memory_id)
    _opt_require("rename_entity", "new_name", opts)

    claims = get_claims_from_context()
    tenant_id = get_tenant_filter(claims)
    owner_id = claims["sub"]

    session, gen = await get_db_session()
    try:
        embedding_service = get_embedding_service()
        return await rename_entity(
            entity_id=uuid_module.UUID(memory_id),
            new_name=opts["new_name"],
            session=session,
            embedding_service=embedding_service,
            tenant_id=tenant_id,
            owner_id=owner_id,
        )
    finally:
        await release_db_session(gen)
