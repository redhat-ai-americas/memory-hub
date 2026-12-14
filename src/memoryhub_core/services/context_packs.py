"""Context packs assemble authorized memories through the shared search path."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.knowledge import ContextPack
from memoryhub_core.queries import knowledge as knowledge_queries
from memoryhub_core.queries import projects as project_queries
from memoryhub_core.services.audit import stage_event
from memoryhub_core.services.embeddings import EmbeddingService
from memoryhub_core.services.memory import search_memories


def _validate(fields: dict, access: Access) -> dict:
    values = dict(fields)
    if "name" in values and (not isinstance(values["name"], str) or not 1 <= len(values["name"].strip()) <= 255):
        raise ValueError("A context pack needs a name of at most 255 characters")
    if "token_budget" in values and (not isinstance(values["token_budget"], int)
                                     or not 100 <= values["token_budget"] <= 100_000):
        raise ValueError("Token budget must be between 100 and 100000")
    if "visibility" in values and values["visibility"] not in ("private", "project"):
        raise ValueError("Visibility must be private or project")
    if (values.get("visibility") == "project" and "project_id" in values
            and values["project_id"] not in access.human_projects):
        raise LookupError("Project not found")
    if "queries" in values:
        queries = values["queries"]
        if not isinstance(queries, list) or len(queries) > 10:
            raise ValueError("At most ten saved searches are allowed")
        for query in queries:
            if (not isinstance(query, dict) or not isinstance(query.get("query"), str)
                    or not 1 <= len(query["query"].strip()) <= 8000
                    or not isinstance(query.get("max_results", 5), int)
                    or not 1 <= query.get("max_results", 5) <= 50
                    or not isinstance(query.get("weight_threshold", 0), (float, int))
                    or not 0 <= query.get("weight_threshold", 0) <= 1):
                raise ValueError("Invalid saved search")
            if query.get("project") and query["project"] not in access.human_projects:
                raise LookupError("Project not found")
    if "agents" in values:
        agents = values["agents"]
        if not isinstance(agents, list) or any(not isinstance(agent, str) for agent in agents):
            raise ValueError("Attached agents must be a list of names")
        if not set(agents).issubset(access.agents):
            raise PermissionError("Only owned agents can be attached")
    if "pinned" in values and (not isinstance(values["pinned"], list) or len(values["pinned"]) > 100):
        raise ValueError("At most 100 memories can be pinned")
    return values


def _row(pack: ContextPack, access: Access, *, visible_pins: list[str] | None = None) -> dict:
    mine = pack.owner_id == access.principal.username
    return {
        "id": str(pack.id), "owner": access.visible_identity(pack.owner_id),
        "name": pack.name, "description": pack.description,
        "pinned": pack.pinned if mine else (visible_pins or []),
        "queries": pack.queries, "token_budget": pack.token_budget,
        "visibility": pack.visibility, "project": pack.project_id,
        "read_only": not mine, "agents": pack.agents if mine else [],
        "created_at": pack.created_at, "updated_at": pack.updated_at,
        "last_render": None, "mine": mine, "can_edit": mine,
    }


async def _safe_pins(db: AsyncSession, access: Access, pack: ContextPack) -> list[str]:
    ids = [uuid.UUID(value) for value in pack.pinned]
    visible = await knowledge_queries.visible_memories(db, access, ids)
    allowed = {str(node.id) for node in visible}
    if pack.visibility == "project":
        allowed &= {str(node.id) for node in visible if node.scope in ("project", "organizational", "enterprise")
                    and (node.scope != "project" or node.scope_id == pack.project_id)}
    return [value for value in pack.pinned if value in allowed]


async def list_packs(db: AsyncSession, access: Access) -> list[dict]:
    rows = []
    for pack in await knowledge_queries.packs(db, access):
        rows.append(_row(pack, access, visible_pins=await _safe_pins(db, access, pack)))
    return rows


async def create_pack(db: AsyncSession, access: Access, fields: dict) -> ContextPack:
    if access.principal.role != "user":
        raise PermissionError("Context packs are available to people only")
    values = _validate(fields, access)
    if values.get("visibility") == "project" and not values.get("project_id"):
        raise ValueError("A project pack needs a project")
    if values.get("visibility") == "project" and not await project_queries.writable_human_project(
        db, access, values["project_id"],
    ):
        raise PermissionError("Project write access is required")
    pack = ContextPack(
        id=uuid.uuid4(), tenant_id=access.principal.tenant_id, owner_id=access.principal.username,
        name=values["name"].strip(), description=values.get("description"),
        pinned=values.get("pinned", []), queries=values.get("queries", []),
        token_budget=values.get("token_budget", 4000), visibility=values.get("visibility", "private"),
        project_id=values.get("project_id"), agents=values.get("agents", []),
    )
    await _validate_pins(db, access, pack)
    db.add(pack)
    stage_event(db, actor_id=access.principal.username, tenant_id=pack.tenant_id,
                event_type="knowledge.pack_created", scope="project" if pack.project_id else "user",
                owner_id=pack.owner_id, metadata={"pack_id": str(pack.id)})
    await db.commit()
    await db.refresh(pack)
    return pack


async def _validate_pins(db: AsyncSession, access: Access, pack: ContextPack) -> None:
    try:
        ids = [uuid.UUID(value) for value in pack.pinned]
    except (ValueError, TypeError) as exc:
        raise ValueError("Pinned memory IDs must be UUIDs") from exc
    visible = await knowledge_queries.visible_memories(db, access, ids)
    if len({node.id for node in visible}) != len(set(ids)):
        raise LookupError("A pinned memory is not available")
    if pack.visibility == "project" and any(
        node.scope not in ("project", "organizational", "enterprise")
        or (node.scope == "project" and node.scope_id != pack.project_id)
        for node in visible
    ):
        raise ValueError("A shared pack can pin only memories visible to the project")


async def update_pack(db: AsyncSession, access: Access, pack_id: uuid.UUID, fields: dict) -> None:
    pack = await knowledge_queries.pack(db, access, pack_id, lock=True)
    if pack is None:
        raise LookupError("Context pack not found")
    if pack.owner_id != access.principal.username:
        raise PermissionError("Only the pack owner may change it")
    values = _validate(fields, access)
    for key, value in values.items():
        if key in {"name", "description", "pinned", "queries", "token_budget", "visibility", "project_id", "agents"}:
            setattr(pack, key, value)
    if pack.visibility == "project" and not pack.project_id:
        raise ValueError("A project pack needs a project")
    if pack.visibility == "project" and pack.project_id not in access.human_projects:
        raise LookupError("Project not found")
    if pack.visibility == "project" and not await project_queries.writable_human_project(db, access, pack.project_id):
        raise PermissionError("Project write access is required")
    await _validate_pins(db, access, pack)
    pack.updated_at = datetime.now(UTC)
    stage_event(db, actor_id=access.principal.username, tenant_id=pack.tenant_id,
                event_type="knowledge.pack_updated", scope="project" if pack.project_id else "user",
                owner_id=pack.owner_id, metadata={"pack_id": str(pack.id)})
    await db.commit()


async def delete_pack(db: AsyncSession, access: Access, pack_id: uuid.UUID) -> None:
    pack = await knowledge_queries.pack(db, access, pack_id, lock=True)
    if pack is None:
        raise LookupError("Context pack not found")
    if pack.owner_id != access.principal.username:
        raise PermissionError("Only the pack owner may delete it")
    stage_event(db, actor_id=access.principal.username, tenant_id=pack.tenant_id,
                event_type="knowledge.pack_deleted", scope="project" if pack.project_id else "user",
                owner_id=pack.owner_id, metadata={"pack_id": str(pack.id)})
    await db.delete(pack)
    await db.commit()


async def render_pack(db: AsyncSession, access: Access, pack_id: uuid.UUID,
                      embedding: EmbeddingService) -> dict:
    pack = await knowledge_queries.pack(db, access, pack_id)
    if pack is None:
        raise LookupError("Context pack not found")
    visible_ids = await _safe_pins(db, access, pack)
    pinned = await knowledge_queries.visible_memories(db, access, [uuid.UUID(value) for value in visible_ids])
    by_id = {str(node.id): node for node in pinned}
    candidates = [(by_id[value], "pinned") for value in visible_ids if value in by_id]
    scopes, projects, roles, campaigns = access.search_grants()
    for index, query in enumerate(pack.queries):
        project = query.get("project")
        if project and project not in access.human_projects:
            continue
        hits = await search_memories(
            query["query"], db, embedding, tenant_id=access.principal.tenant_id,
            weight_threshold=query.get("weight_threshold", 0),
            max_results=query.get("max_results", 5), authorized_scopes=scopes,
            project_ids={project} if project else projects,
            role_names=roles, campaign_ids=campaigns,
        )
        rows = await knowledge_queries.visible_memories(db, access, [hit.id for hit, _score in hits])
        allowed = {row.id: row for row in rows}
        candidates.extend((allowed[hit.id], f"search:{index}") for hit, _score in hits if hit.id in allowed
                          and (not project or allowed[hit.id].scope_id == project))
    items, over_budget, markdown = [], [], []
    seen, tokens = set(), 0
    for node, source in candidates:
        if node.id in seen:
            continue
        seen.add(node.id)
        text = node.content if node.storage_type == "inline" else node.stub
        estimate = max(1, (len(text) + 3) // 4)
        item = {"id": str(node.id), "stub": node.stub, "scope": node.scope,
                "text": text, "source": source, "tokens": estimate, "weight": node.weight}
        if tokens + estimate > pack.token_budget:
            over_budget.append({key: item[key] for key in ("id", "stub", "source", "tokens")})
            continue
        tokens += estimate
        items.append(item)
        markdown.append(f"- {text}")
    return {
        "items": items, "tokens": tokens, "budget": pack.token_budget,
        "over_budget": over_budget, "hidden": 0,
        "missing": len(pack.pinned) - len(visible_ids) if pack.owner_id == access.principal.username else 0,
        "markdown": "\n".join(markdown), "rendered_at": datetime.now(UTC).isoformat(),
        "as": access.principal.username,
    }


async def get_pack(db: AsyncSession, access: Access, pack_id: uuid.UUID,
                   embedding: EmbeddingService) -> dict:
    pack = await knowledge_queries.pack(db, access, pack_id)
    if pack is None:
        raise LookupError("Context pack not found")
    safe = await _safe_pins(db, access, pack)
    return {**_row(pack, access, visible_pins=safe),
            "render": await render_pack(db, access, pack_id, embedding),
            "my_agents": sorted(access.agents) if pack.owner_id == access.principal.username else []}
