"""Human memory views: the browser list, its timeline and one memory's detail.

The BFF pages and the review flows read memories through these functions, so
row visibility, redaction and the actions offered on a memory are decided
once, here.

Visibility. Rows are selected with the SQL predicates of
``authorization.human.Access`` before paging, counting and grouping, so a
hidden row is never counted, paged or shown (#667). A person sees the live
memories they may read. An Admin sees the categories ``Access.clause``
admits, in every lifecycle state, with content only where
``Access.can_see_content`` allows it. The author of a removed memory
(quarantined or deleted, outside personal scope) may open it by ID to ask for
it back; its content stays hidden.

Actions. ``capabilities`` publishes, for one memory, exactly the checks the
mutations repeat under lock: write, delete, quarantine and release,
contradiction reports, restore and hard-delete requests, and promotion. A
page shows an action only when its capability is true.

MCP reads a memory through ``services.memory.read_memory`` with token
authorization and shares the version walker and version fields
(``services.memory.get_memory_history``) with ``memory_versions``.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from importlib import import_module

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.memory import MemoryNode, MemoryRelationship
from memoryhub_core.models.requests import ReviewRequest
from memoryhub_core.queries import browse as browse_queries
from memoryhub_core.queries import contradictions as contradiction_queries
from memoryhub_core.queries import memories as memory_queries
from memoryhub_core.queries.audit import read_count
from memoryhub_core.queries.deletion import delete_capabilities
from memoryhub_core.queries.filters import MemoryFilters, QueryValidationError, browse_conditions
from memoryhub_core.services.curation.similarity import get_similar_memories
from memoryhub_core.services.exceptions import MemoryNotFoundError
from memoryhub_core.services.memory import get_memory_history
from memoryhub_core.services.promotion import PROMOTION_ORDER

CONTENT_HIDDEN = "Content hidden"
PREVIEW_CHARS = 240
# Core search_memories uses this default when deciding full text versus stub.
DEFAULT_FULL_WEIGHT = 0.8
CONTRADICTION_THRESHOLD = 5  # Existing MCP manage_curation threshold.
LIFECYCLE_REQUESTS = ("restore", "hard_delete")
TIMELINE_BUCKETS = ("day", "week", "month")
TIMELINE_FIELDS = ("created", "updated")
MAX_TIMELINE_BUCKETS = 400
MAX_TIMELINE_POINTS = 1500
MAX_VERSIONS = 100


# ---------------------------------------------------------------------------
# Visibility
# ---------------------------------------------------------------------------


def _authored(access: Access, node: MemoryNode) -> bool:
    return node.owner_id in access.identities or node.actor_id in access.identities


def _removed(node: MemoryNode) -> bool:
    return node.deleted_at is not None or node.status == "quarantined"


def can_open(access: Access, node: MemoryNode) -> bool:
    """Whether ``node`` may be shown at all; content is decided separately."""
    if node.tenant_id != access.principal.tenant_id:
        return False
    if access.principal.role == "admin":
        return access.can_read(node)
    if access.can_see_content(node):
        return True
    # The author asks for a removed memory back; moderators decide (services.requests).
    return node.scope != "user" and _removed(node) and _authored(access, node)


def _open_clause(access: Access, node=MemoryNode):
    """SQL form of ``can_open``."""
    if access.principal.role == "admin":
        return access.clause(node)
    identities = list(access.identities)
    return or_(
        access.live_content_clause(node),
        and_(
            node.tenant_id == access.principal.tenant_id,
            node.scope != "user",
            or_(node.deleted_at.is_not(None), node.status == "quarantined"),
            or_(node.owner_id.in_(identities), node.actor_id.in_(identities)),
        ),
    )


def lifecycle_state(node: MemoryNode) -> str:
    if node.deleted_at is not None:
        return "deleted"
    return "quarantined" if node.status == "quarantined" else "active"


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------


def promotion_targets(access: Access, node: MemoryNode) -> list[str]:
    """Scopes ``services.requests.create_request`` accepts for a promotion of ``node``."""
    if access.principal.role != "user" or not access.can_write(node) or node.scope not in PROMOTION_ORDER:
        return []
    if node.scope == "user":
        return ["project"]
    return ["organizational"] if node.scope == "project" else []


def capabilities(access: Access, node: MemoryNode, *, deletable: bool, pending: dict[str, bool]) -> dict:
    """The actions this person may take on ``node``.

    ``pending`` maps an open lifecycle request kind on the memory to whether
    the caller raised it (``open_lifecycle_requests``).
    """
    user = access.principal.role == "user"
    moderate = access.can_moderate(node)
    write = access.can_write(node)
    return {
        "write": write,
        "moderate": moderate,
        "delete": deletable,
        "quarantine": moderate and node.status == "active",
        "unquarantine": moderate and node.status == "quarantined",
        # The report route reauthorizes the write grant under lock.
        "report_contradiction": write,
        "request_restore": (
            user and node.scope != "user" and _removed(node) and _authored(access, node) and "restore" not in pending
        ),
        # A second open request would only wait for the same decision.
        "request_hard_delete": (
            not user
            and node.scope != "user"
            and access.can_read(node)
            and access.moderates_scope(node.scope, node.scope_id, node.owner_id)
            and "hard_delete" not in pending
        ),
        "promote": promotion_targets(access, node),
    }


async def open_lifecycle_requests(
    db: AsyncSession, access: Access, ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, bool]]:
    """Open restore and hard-delete requests per memory, without who raised them.

    A person sees only their own requests. An Admin sees the requests on
    memories they may open, never the requester: a moderator learns that a
    decision waits, not who asked (#667).
    """
    if not ids:
        return {}
    stmt = select(ReviewRequest.memory_id, ReviewRequest.kind, ReviewRequest.requested_by).where(
        ReviewRequest.tenant_id == access.principal.tenant_id,
        ReviewRequest.memory_id.in_(ids),
        ReviewRequest.state == "open",
        ReviewRequest.kind.in_(LIFECYCLE_REQUESTS),
    )
    if access.principal.role == "user":
        stmt = stmt.where(ReviewRequest.requested_by.in_(access.identities))
    found: dict[uuid.UUID, dict[str, bool]] = {}
    for memory_id, kind, requested_by in (await db.execute(stmt)).all():
        kinds = found.setdefault(memory_id, {})
        kinds[kind] = kinds.get(kind, False) or requested_by in access.identities
    return found


def _pending_list(pending: dict[str, bool]) -> list[dict]:
    return [{"kind": kind, "mine": mine} for kind, mine in sorted(pending.items())]


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


def memory_row(
    access: Access,
    node: MemoryNode,
    *,
    deletable: bool,
    pending: dict[str, bool],
    branches: Counter | None = None,
    open_contradictions: int = 0,
    entities: list[dict] | None = None,
) -> dict:
    """One memory as the browser lists it, redacted for this person."""
    hidden = not access.can_see_content(node)
    branches = branches or Counter()
    entities = [] if hidden else (entities or [])
    caps = capabilities(access, node, deletable=deletable, pending=pending)
    return {
        "id": str(node.id),
        "stub": CONTENT_HIDDEN if hidden else node.stub,
        "content_preview": "" if hidden else node.content[:PREVIEW_CHARS],
        "scope": node.scope,
        "scope_id": node.scope_id,
        "owner_id": access.visible_identity(node.owner_id),
        "actor_id": access.visible_identity(node.actor_id),
        "driver_id": access.visible_identity(node.driver_id),
        "domains": [] if hidden else (node.domains or []),
        "weight": node.weight,
        "version": node.version,
        "is_current": node.is_current,
        "status": node.status,
        "lifecycle": lifecycle_state(node),
        "pending_requests": _pending_list(pending),
        "content_type": node.content_type,
        "branch_count": sum(branches.values()),
        "branch_summary": [{"type": kind, "count": count} for kind, count in branches.items()],
        "open_contradictions": open_contradictions,
        "near_duplicate": None,
        "created_at": node.created_at,
        "updated_at": node.updated_at,
        "deleted_at": node.deleted_at,
        "relevant_until": node.relevant_until,
        "score": None,
        "entities": entities,
        "entity_count": len(entities),
        "redacted": hidden,
        "capabilities": caps,
        "can_delete": deletable,
    }


def memory_brief(access: Access, node: MemoryNode) -> dict:
    hidden = not access.can_see_content(node)
    return {
        "id": str(node.id),
        "stub": CONTENT_HIDDEN if hidden else node.stub,
        "scope": node.scope,
        "scope_id": node.scope_id,
        "owner_id": access.visible_identity(node.owner_id),
        "weight": node.weight,
        "version": node.version,
        "is_current": node.is_current,
        "status": node.status,
        "lifecycle": lifecycle_state(node),
        "created_at": node.created_at,
        "updated_at": node.updated_at,
        "redacted": hidden,
        "capabilities": {"write": access.can_write(node), "moderate": access.can_moderate(node)},
    }


# ---------------------------------------------------------------------------
# Browser
# ---------------------------------------------------------------------------


async def browse(
    db: AsyncSession,
    access: Access,
    filters: MemoryFilters,
    *,
    sort: str = "updated",
    order: str = "desc",
    page: int = 1,
    per_page: int = 20,
    query_embedding: list[float] | None = None,
) -> dict:
    """One page of the memory browser with its tab counts and facets."""
    total, nodes, branch_counts, report_counts, entities, search_mode, scores = await browse_queries.browse_page(
        db, access, filters, sort=sort, order=order, page=page, per_page=per_page,
        query_embedding=query_embedding,
    )
    ids = [node.id for node in nodes]
    duplicates = await browse_queries.near_duplicate_scores(db, access, ids)
    deletable = await delete_capabilities(db, access, list(nodes))
    pending = await open_lifecycle_requests(db, access, ids)
    items = [
        memory_row(
            access,
            node,
            deletable=deletable[node.id],
            pending=pending.get(node.id, {}),
            branches=branch_counts.get(node.id),
            open_contradictions=report_counts.get(node.id, 0),
            entities=entities.get(node.id),
        )
        for node in nodes
    ]
    for item in items:
        item["score"] = scores.get(uuid.UUID(item["id"]))
        item["near_duplicate"] = duplicates.get(uuid.UUID(item["id"]))
    tabs, facets = await browse_queries.browse_facets(db, access)
    admin = access.principal.role == "admin"
    return {
        "items": items,
        "total": total,
        "page": page,
        "per_page": per_page,
        "search_mode": search_mode,
        "metadata_only": admin,
        "hidden_scopes": ["user", "enterprise"] if admin else [],
        "tab_counts": tabs,
        "facets": facets,
    }


async def timeline(
    db: AsyncSession,
    access: Access,
    filters: MemoryFilters,
    *,
    bucket: str = "day",
    field: str = "created",
    start: date | None = None,
    end: date | None = None,
) -> dict:
    """Memories per day, week or month, over the browser's own selection.

    The buckets count exactly the rows ``browse`` would page through for the
    same filters: the same SQL conditions, grouped in the database (UTC).
    """
    if bucket not in TIMELINE_BUCKETS:
        raise QueryValidationError("Invalid timeline bucket")
    if field not in TIMELINE_FIELDS:
        raise QueryValidationError("Invalid timeline field")
    if start and end and start > end:
        raise QueryValidationError("Invalid timeline range")
    column = MemoryNode.created_at if field == "created" else MemoryNode.updated_at
    where = browse_conditions(access, filters)
    if start:
        where.append(column >= start)
    if end:
        where.append(column < end + timedelta(days=1))
    period = func.date_trunc(bucket, func.timezone("UTC", column)).label("period")
    rows = (
        await db.execute(
            select(period, func.count())
            .select_from(MemoryNode)
            .where(*where)
            .group_by(period)
            .order_by(period.desc())
            .limit(MAX_TIMELINE_BUCKETS + 1)
        )
    ).all()
    truncated = len(rows) > MAX_TIMELINE_BUCKETS
    rows = sorted(rows[:MAX_TIMELINE_BUCKETS])
    return {
        "bucket": bucket,
        "field": field,
        "buckets": [{"start": value.date().isoformat(), "count": count} for value, count in rows],
        "total": sum(count for _, count in rows),
        "truncated": truncated,
    }


async def timeline_points(
    db: AsyncSession, access: Access, filters: MemoryFilters, *,
    days: int = 0, field: str = "created", max_items: int = MAX_TIMELINE_POINTS,
) -> dict:
    """Visible memories as timeline points with the browser's exact selection."""
    if field not in TIMELINE_FIELDS or days not in (0, 7, 30, 90, 365):
        raise QueryValidationError("Invalid timeline option")
    if max_items < 1 or max_items > MAX_TIMELINE_POINTS:
        raise QueryValidationError("Invalid timeline limit")
    now = datetime.now(UTC)
    total, first, nodes = await browse_queries.timeline_points(
        db, access, filters, field=field, days=days, limit=max_items, now=now,
    )
    return {
        "items": [
            {
                "id": str(node.id),
                "at": getattr(node, f"{field}_at"),
                "scope": node.scope,
                "scope_id": node.scope_id,
                "stub": node.stub if access.can_see_content(node) else CONTENT_HIDDEN,
                "weight": node.weight,
                "created_at": node.created_at,
                "updated_at": node.updated_at,
                "version": node.version,
                "owner_id": access.visible_identity(node.owner_id),
                "domains": node.domains or [] if access.can_see_content(node) else [],
                "redacted": not access.can_see_content(node),
            }
            for node in nodes
        ],
        "total": total,
        "first": first,
        "now": now,
        "truncated": total > max_items,
    }


# ---------------------------------------------------------------------------
# Detail
# ---------------------------------------------------------------------------


async def _openable(db: AsyncSession, access: Access, memory_id: uuid.UUID) -> MemoryNode:
    node = (
        await db.execute(
            select(MemoryNode).where(
                MemoryNode.id == memory_id,
                MemoryNode.tenant_id == access.principal.tenant_id,
                _open_clause(access),
            )
        )
    ).scalar_one_or_none()
    if node is None or not can_open(access, node):
        raise MemoryNotFoundError(memory_id)
    return node


async def _rows(db: AsyncSession, access: Access, ids) -> dict[uuid.UUID, MemoryNode]:
    ids = list(ids)
    if not ids:
        return {}
    rows = (
        await db.execute(
            select(MemoryNode).where(
                MemoryNode.id.in_(ids),
                MemoryNode.tenant_id == access.principal.tenant_id,
                _open_clause(access),
            )
        )
    ).scalars().all()
    return {row.id: row for row in rows if can_open(access, row)}


def _version(access: Access, row: MemoryNode) -> dict:
    hidden = not access.can_see_content(row)
    return {
        "id": str(row.id),
        "version": row.version,
        "is_current": row.is_current,
        "stub": CONTENT_HIDDEN if hidden else row.stub,
        "content": "" if hidden else row.content,
        "weight": row.weight,
        "owner_id": access.visible_identity(row.owner_id),
        "actor_id": access.visible_identity(row.actor_id),
        "driver_id": access.visible_identity(row.driver_id),
        "status": row.status,
        "created_at": row.created_at,
        "deleted_at": row.deleted_at,
        "redacted": hidden,
    }


async def memory_versions(
    db: AsyncSession, access: Access, memory_id: uuid.UUID, *, offset: int = 0, limit: int = MAX_VERSIONS
) -> dict:
    """The version chain of a memory this person may open, newest first.

    Every version is reauthorized with the same rule as the memory: an
    ownership or scope change along the chain never exposes an older row.
    """
    await _openable(db, access, memory_id)
    return await _versions(db, access, memory_id, offset=offset, limit=limit)


async def _versions(db: AsyncSession, access: Access, memory_id: uuid.UUID, *, offset: int, limit: int) -> dict:
    history = await get_memory_history(
        memory_id=memory_id, session=db, tenant_id=access.principal.tenant_id, max_versions=10_000
    )
    rows = await _rows(db, access, [entry.id for entry in history["versions"]])
    visible = [_version(access, rows[entry.id]) for entry in history["versions"] if entry.id in rows]
    page = visible[offset : offset + limit]
    return {
        "versions": page,
        "total_versions": len(visible),
        "has_more": offset + limit < len(visible),
        "offset": offset,
    }


async def _entities(db: AsyncSession, tenant: str, ids: list[uuid.UUID]) -> dict[uuid.UUID, list[dict]]:
    if not ids:
        return {}
    entity = aliased(MemoryNode)
    rows = (
        await db.execute(
            select(MemoryRelationship.source_id, entity.id, entity.content, entity.branch_type)
            .join(entity, entity.id == MemoryRelationship.target_id)
            .where(
                MemoryRelationship.source_id.in_(ids),
                MemoryRelationship.tenant_id == tenant,
                MemoryRelationship.relationship_type == "mentions",
                MemoryRelationship.valid_until.is_(None),
                entity.tenant_id == tenant,
                entity.scope == "entity",
                entity.status == "active",
                entity.is_current.is_(True),
                entity.deleted_at.is_(None),
            )
            .order_by(entity.content)
        )
    ).all()
    found: dict[uuid.UUID, list[dict]] = {}
    for source_id, entity_id, name, kind in rows:
        found.setdefault(source_id, []).append(
            {"id": str(entity_id), "name": name, "type": (kind or "").removeprefix("entity:")}
        )
    return found


async def memory_detail(db: AsyncSession, access: Access, memory_id: uuid.UUID) -> dict:
    """Everything the memory page shows, decided for this person.

    Raises ``MemoryNotFoundError`` for a memory the person may not open, in
    or outside the tenant alike.
    """
    tenant = access.principal.tenant_id
    seed = await _openable(db, access, memory_id)
    hidden = not access.can_see_content(seed)

    history = await _versions(db, access, seed.id, offset=0, limit=MAX_VERSIONS)

    branches = []
    if seed.deleted_at is None:
        children = (
            await db.execute(
                select(MemoryNode)
                .where(
                    MemoryNode.parent_id == seed.id,
                    MemoryNode.tenant_id == tenant,
                    MemoryNode.is_current.is_(True),
                    MemoryNode.deleted_at.is_(None),
                    access.clause(),
                )
                .order_by(MemoryNode.created_at)
            )
        ).scalars().all()
        branches = [
            {
                "id": str(child.id),
                "branch_type": child.branch_type,
                "stub": child.stub if access.can_see_content(child) else CONTENT_HIDDEN,
                "content": child.content if access.can_see_content(child) else "",
                "actor_id": access.visible_identity(child.actor_id),
                "created_at": child.created_at,
                "redacted": not access.can_see_content(child),
            }
            for child in children
            if access.can_read(child)
        ]

    entities = [] if hidden else (await _entities(db, tenant, [seed.id])).get(seed.id, [])

    relationships = []
    if seed.deleted_at is None:
        edges = await memory_queries.relationships_touching(db, [seed.id], tenant)
        others = await _rows(
            db, access, {edge.target_id if edge.source_id == seed.id else edge.source_id for edge in edges}
        )
        for edge in edges:
            other = others.get(edge.target_id if edge.source_id == seed.id else edge.source_id)
            # Hidden neighbours are skipped and not counted: a count would
            # reveal memories this person may not see (#667).
            if other is None or other.deleted_at is not None:
                continue
            relationships.append(
                {
                    "id": str(edge.id),
                    "type": edge.relationship_type,
                    "direction": "out" if edge.source_id == seed.id else "in",
                    "created_by": access.visible_identity(edge.created_by),
                    "created_at": edge.created_at,
                    "other": memory_brief(access, other),
                }
            )

    contradictions = []
    if not hidden:
        contradictions = [
            {
                "id": str(report.id),
                "observed_behavior": report.observed_behavior,
                "confidence": report.confidence,
                "reporter": access.visible_identity(report.reporter),
                "created_at": report.created_at,
                "resolved": report.resolved,
            }
            for report in await contradiction_queries.for_memory(db, seed.id, tenant)
        ]

    similar = []
    if not hidden and seed.embedding is not None:
        try:
            matches = await get_similar_memories(seed.id, db, tenant_id=tenant, max_results=10)
        except (MemoryNotFoundError, SQLAlchemyError):
            matches = {"results": []}
        found = await _rows(db, access, [uuid.UUID(str(item["id"])) for item in matches["results"]])
        for item in matches["results"]:
            match = found.get(uuid.UUID(str(item["id"])))
            if match is not None and access.can_see_content(match):
                similar.append({**memory_brief(access, match), "score": item["score"]})

    parent_id = None
    if seed.parent_id:
        parent = (await _rows(db, access, [seed.parent_id])).get(seed.parent_id)
        parent_id = str(parent.id) if parent is not None else None

    deletable = (await delete_capabilities(db, access, [seed]))[seed.id]
    pending = (await open_lifecycle_requests(db, access, [seed.id])).get(seed.id, {})
    caps = capabilities(access, seed, deletable=deletable, pending=pending)
    memory = {
        **memory_brief(access, seed),
        "capabilities": caps,
        "can_delete": deletable,
        "content": "" if hidden else seed.content,
        "logical_id": str(seed.logical_id) if seed.logical_id else None,
        "parent_id": parent_id,
        "branch_type": seed.branch_type,
        "actor_id": access.visible_identity(seed.actor_id),
        "driver_id": access.visible_identity(seed.driver_id),
        "tenant_id": tenant,
        "domains": [] if hidden else (seed.domains or []),
        "content_type": seed.content_type,
        "source": None if hidden else seed.source,
        "metadata": None if hidden else seed.metadata_,
        "upstream_trust_level": seed.upstream_trust_level,
        "relevant_until": seed.relevant_until,
        "deleted_at": seed.deleted_at,
        "expires_at": seed.expires_at,
        "embedding_dims": None if hidden or seed.embedding is None else len(seed.embedding),
        "injection": "full" if seed.weight >= DEFAULT_FULL_WEIGHT else "stub",
        "full_content_threshold": DEFAULT_FULL_WEIGHT,
        "entities": entities,
        "pending_requests": _pending_list(pending),
    }
    return {
        "memory": memory,
        "versions": history["versions"],
        "total_versions": history["total_versions"],
        "branches": branches,
        "relationships": relationships,
        "relationships_omitted": 0,
        "contradictions": contradictions,
        "contradiction_threshold": CONTRADICTION_THRESHOLD,
        "similar": similar,
        "access_count": await read_count(db, seed.id, tenant),
    }


async def memory_source(db: AsyncSession, access: Access, memory_id: uuid.UUID) -> dict:
    """Recorded provenance for a memory, with the detail view's visibility rules.

    A source reference is optional: ordinary agent writes have no document or
    conversation link. The detail projection already redacts metadata and
    branches for a viewer who may open a removed memory without its content.
    """
    detail = await memory_detail(db, access, memory_id)
    memory = detail["memory"]
    metadata = memory["metadata"] or {}
    extraction = metadata.get("extraction_source")
    if not isinstance(extraction, dict):
        extraction = {}

    def reference(value: object) -> str | None:
        return value if isinstance(value, str) and value else None

    provenance = {
        "source": memory["source"],
        "upstream_trust_level": memory["upstream_trust_level"],
        "actor_id": memory["actor_id"],
        "created_at": memory["created_at"],
        "document_id": reference(metadata.get("document_id")),
        "conversation_id": reference(metadata.get("conversation_id")) or reference(extraction.get("thread_id")),
        "extraction_run_id": reference(metadata.get("extraction_run_id")),
        "provenance": [
            {"id": branch["id"], "content": branch["content"], "created_at": branch["created_at"]}
            for branch in detail["branches"]
            if branch["branch_type"] == "provenance" and not branch["redacted"]
        ],
    }
    try:
        knowledge_documents = import_module("memoryhub_core.services.knowledge_documents")
    except ModuleNotFoundError as exc:
        if exc.name != "memoryhub_core.services.knowledge_documents":
            raise
        document_source = {"linked": False}
    else:
        try:
            document_source = await knowledge_documents.memory_source(db, access, memory_id)
        except LookupError:
            document_source = {"linked": False}
    return {**provenance, **document_source}
