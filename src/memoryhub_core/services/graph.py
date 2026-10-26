"""Graph relationship service — create, delete, traverse, and query graph edges.

All functions are async and accept an explicit AsyncSession. Relationships are
directed edges between memory nodes with a constrained type vocabulary.

Temporal validity (#170): edges have valid_from and valid_until columns.
Active edges have valid_until IS NULL. The ``active_at`` helper builds the
SQL filter for time-scoped queries. ``invalidate_relationship`` sets
valid_until without deleting the row, preserving the audit trail.
"""

import uuid
from collections import deque
from datetime import UTC, datetime

from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.memory import MemoryNode, MemoryRelationship
from memoryhub_core.models.schemas import (
    RelationshipCreate,
    RelationshipRead,
)
from memoryhub_core.services.exceptions import (
    CrossTenantRelationshipError,
    EntryStepResolutionError,
    MemoryNotFoundError,
    RelationshipNotFoundError,
)
from memoryhub_core.services.memory import node_to_read

_MAX_DEPTH_CAP = 10
_MAX_HOPS_CAP = 5

# Procedural localization walks only these edges. ``find_related`` itself
# stays unfiltered unless the caller passes a list — general graph walks
# must still see ``related_to`` and the other pre-existing types.
PROCEDURAL_RELATIONSHIP_TYPES: tuple[str, ...] = (
    "precedes",
    "requires",
    "alternative_to",
)


def _active_edges_filter(as_of: datetime | None = None):
    """SQLAlchemy filter for temporally active relationship edges.

    When as_of is None, returns only currently active edges (valid_until IS NULL).
    When as_of is a datetime, returns edges active at that point in time.
    """
    if as_of is None:
        return MemoryRelationship.valid_until.is_(None)
    return and_(
        MemoryRelationship.valid_from <= as_of,
        or_(
            MemoryRelationship.valid_until.is_(None),
            MemoryRelationship.valid_until > as_of,
        ),
    )


_MAX_NEIGHBORS_CAP = 3
_NEIGHBOR_ROW_LIMIT = 500


async def collect_graph_neighbors(
    seed_ids: list[uuid.UUID],
    session: AsyncSession,
    *,
    tenant_id: str,
    max_depth: int = 1,
    relationship_types: list[str] | None = None,
    as_of: datetime | None = None,
) -> dict[uuid.UUID, int]:
    """Return {node_id: min_hop_distance} for all neighbors reachable from seed_ids.

    Uses a recursive CTE bounded by max_depth (hard cap 3). Filters on
    tenant, excludes soft-deleted nodes, and respects temporal validity
    via as_of. Seed IDs themselves are excluded from the result.
    """
    if not seed_ids:
        return {}

    max_depth = min(max_depth, _MAX_NEIGHBORS_CAP)

    # Build the temporal edge filter clause. When as_of is None we only
    # want currently active edges (valid_until IS NULL). When as_of is
    # given, we want edges whose validity window contains that timestamp.
    if as_of is None:
        temporal_clause = "mr.valid_until IS NULL"
        params: dict = {
            "seed_ids": [str(sid) for sid in seed_ids],
            "max_depth": max_depth,
            "tenant_id": tenant_id,
        }
    else:
        temporal_clause = (
            "mr.valid_from <= :as_of AND (mr.valid_until IS NULL OR mr.valid_until > :as_of)"
        )
        params = {
            "seed_ids": [str(sid) for sid in seed_ids],
            "max_depth": max_depth,
            "tenant_id": tenant_id,
            "as_of": as_of,
        }

    rel_type_clause = ""
    if relationship_types:
        rel_type_clause = "AND mr.relationship_type = ANY(:rel_types)"
        params["rel_types"] = relationship_types

    sql = text(f"""
        WITH RECURSIVE neighbors AS (
            -- Base case: seed nodes at depth 0
            SELECT unnest(CAST(:seed_ids AS uuid[])) AS node_id, 0 AS depth

            UNION ALL

            -- Recursive step: follow edges in both directions
            SELECT
                CASE
                    WHEN mr.source_id = n.node_id THEN mr.target_id
                    ELSE mr.source_id
                END AS node_id,
                n.depth + 1 AS depth
            FROM neighbors n
            JOIN memory_relationships mr
                ON (mr.source_id = n.node_id OR mr.target_id = n.node_id)
            JOIN memory_nodes mn
                ON mn.id = CASE
                    WHEN mr.source_id = n.node_id THEN mr.target_id
                    ELSE mr.source_id
                END
            WHERE n.depth < :max_depth
              AND {temporal_clause}
              AND mr.tenant_id = :tenant_id
              AND mn.deleted_at IS NULL
              AND mn.tenant_id = :tenant_id
              {rel_type_clause}
        )
        SELECT node_id, MIN(depth) AS min_depth
        FROM neighbors
        WHERE depth > 0
        GROUP BY node_id
        LIMIT {_NEIGHBOR_ROW_LIMIT}
    """)

    result = await session.execute(sql, params)
    rows = result.all()

    seed_set = set(seed_ids)
    return {
        uuid.UUID(str(row.node_id)): row.min_depth
        for row in rows
        if uuid.UUID(str(row.node_id)) not in seed_set
    }


async def invalidate_relationship(
    relationship_id: uuid.UUID,
    session: AsyncSession,
    *,
    valid_until: datetime | None = None,
) -> None:
    """Invalidate a relationship by setting valid_until.

    Does not delete the row — preserves the full edge lifecycle for audit.
    Idempotent: no-ops if the edge is already invalidated.

    Raises RelationshipNotFoundError if the edge does not exist.
    """
    now = valid_until or datetime.now(tz=UTC)

    # Verify the relationship exists.
    stmt = select(MemoryRelationship).where(MemoryRelationship.id == relationship_id)
    result = await session.execute(stmt)
    rel = result.scalar_one_or_none()
    if rel is None:
        raise RelationshipNotFoundError(relationship_id)

    # Only update if currently active (idempotent).
    update_stmt = (
        update(MemoryRelationship)
        .where(MemoryRelationship.id == relationship_id)
        .where(MemoryRelationship.valid_until.is_(None))
        .values(valid_until=now)
    )
    await session.execute(update_stmt)


async def create_relationship(
    data: RelationshipCreate,
    session: AsyncSession,
    *,
    commit: bool = True,
) -> RelationshipRead:
    """Create a directed edge between two current memory nodes.

    Raises MemoryNotFoundError if either node is missing or not current.
    Raises ValueError on duplicate edges (unique constraint violation).

    ``commit=False`` lets an existing caller stage several authorized edges
    in one transaction; the default single-edge behavior is unchanged.
    ``commit=False`` adds and flushes the edge inside the caller's
    transaction (#554). On a duplicate it raises ``ValueError`` without
    rolling the session back: the caller owns the transaction and decides
    whether to roll back.

    Tenant isolation: source and target must share a tenant. The edge
    inherits ``tenant_id`` from the source (which equals target tenant by
    the precondition check). Under normal operation this check is
    redundant with the tool-layer authorize_read calls, which already
    reject cross-tenant memory loads; it exists as defense in depth and
    will fire loudly if a caller bypasses authorize_read and hands the
    service two memories from different tenants.
    """
    source, target = await _fetch_both_nodes(data.source_id, data.target_id, session)

    if source.tenant_id != target.tenant_id:
        raise CrossTenantRelationshipError(
            source_id=source.id,
            source_tenant=source.tenant_id,
            target_id=target.id,
            target_tenant=target.tenant_id,
        )

    rel = MemoryRelationship(
        id=uuid.uuid4(),
        source_id=data.source_id,
        target_id=data.target_id,
        relationship_type=data.relationship_type,
        created_by=data.created_by,
        tenant_id=source.tenant_id,
        metadata_=data.metadata,
    )
    session.add(rel)

    try:
        if commit:
            await session.commit()
        else:
            await session.flush()
    except IntegrityError as exc:
        if commit:
            await session.rollback()
        raise ValueError(
            f"Relationship ({data.source_id} --[{data.relationship_type}]--> "
            f"{data.target_id}) already exists"
        ) from exc

    await session.refresh(rel)
    return _relationship_to_read(rel, source_stub=source.stub, target_stub=target.stub)


async def delete_relationship(
    relationship_id: uuid.UUID,
    session: AsyncSession,
) -> None:
    """Delete a relationship by ID.

    Raises MemoryNotFoundError if the relationship does not exist.
    """
    stmt = select(MemoryRelationship).where(MemoryRelationship.id == relationship_id)
    result = await session.execute(stmt)
    rel = result.scalar_one_or_none()

    if rel is None:
        raise RelationshipNotFoundError(relationship_id)

    await session.delete(rel)
    await session.commit()


async def get_relationships(
    node_id: uuid.UUID,
    session: AsyncSession,
    *,
    tenant_id: str,
    relationship_type: str | None = None,
    direction: str = "both",
    as_of: datetime | None = None,
) -> list[RelationshipRead]:
    """Return all relationships for a node, with optional type and direction filters.

    direction: "outgoing" (source=node), "incoming" (target=node), or "both".
    as_of: when provided, returns edges active at that timestamp. When None
           (default), returns only currently active edges.

    Tenant isolation: ``tenant_id`` is a required keyword argument. The
    starting node lookup, the edge query, and the neighbor hydrations
    are all filtered by tenant at the SQL level.
    """
    await _fetch_current_node(node_id, session, tenant_id=tenant_id)

    if direction == "outgoing":
        direction_filter = MemoryRelationship.source_id == node_id
    elif direction == "incoming":
        direction_filter = MemoryRelationship.target_id == node_id
    else:
        direction_filter = or_(
            MemoryRelationship.source_id == node_id,
            MemoryRelationship.target_id == node_id,
        )

    filters = [
        direction_filter,
        MemoryRelationship.tenant_id == tenant_id,
        _active_edges_filter(as_of),
    ]
    if relationship_type is not None:
        filters.append(MemoryRelationship.relationship_type == relationship_type)

    stmt = select(MemoryRelationship).where(and_(*filters))
    result = await session.execute(stmt)
    rels = result.scalars().all()

    if not rels:
        return []

    # Drop edges where either endpoint references a deleted memory.
    # The starting node was already verified live by _fetch_current_node above,
    # so this filter only excludes edges to dangling deleted neighbors. Both
    # the alive-check and the stub hydration are tenant-scoped so cross-tenant
    # nodes are invisible as neighbors even in the belt-and-suspenders case.
    referenced_ids = {r.source_id for r in rels} | {r.target_id for r in rels}
    alive_ids = await _alive_node_ids(referenced_ids, session, tenant_id=tenant_id)
    rels = [r for r in rels if r.source_id in alive_ids and r.target_id in alive_ids]

    if not rels:
        return []

    stubs = await _load_stubs(referenced_ids, session, tenant_id=tenant_id)

    return [
        _relationship_to_read(r, source_stub=stubs.get(r.source_id), target_stub=stubs.get(r.target_id))
        for r in rels
    ]


async def get_subtree(
    node_id: uuid.UUID,
    session: AsyncSession,
    max_depth: int = 5,
) -> dict:
    """Return a node and all its parent_id-based descendants up to max_depth.

    Uses iterative level-by-level ORM queries (portable across PostgreSQL and
    SQLite) rather than a raw recursive CTE. For our shallow trees (3-4 levels
    max), this is equally efficient and avoids UUID format issues across backends.

    Returns:
      {"node": MemoryNodeRead, "children": [...], "total_nodes": int}
    """
    max_depth = min(max_depth, _MAX_DEPTH_CAP)

    # Verify the root exists
    root = await _fetch_current_node(node_id, session)

    # Collect all descendant nodes level by level
    nodes_by_id: dict[uuid.UUID, MemoryNode] = {root.id: root}
    depth_by_id: dict[uuid.UUID, int] = {root.id: 0}
    frontier = [root.id]

    for depth in range(1, max_depth + 1):
        if not frontier:
            break
        stmt = select(MemoryNode).where(
            and_(
                MemoryNode.parent_id.in_(frontier),
                MemoryNode.is_current.is_(True),
                MemoryNode.deleted_at.is_(None),
            )
        )
        result = await session.execute(stmt)
        children = result.scalars().all()
        frontier = []
        for child in children:
            nodes_by_id[child.id] = child
            depth_by_id[child.id] = depth
            frontier.append(child.id)

    # Build parent → children mapping
    children_by_parent: dict[uuid.UUID, list[uuid.UUID]] = {}
    for nid, node in nodes_by_id.items():
        if node.parent_id in nodes_by_id:
            children_by_parent.setdefault(node.parent_id, []).append(nid)

    def _build_subtree(nid: uuid.UUID) -> dict:
        node = nodes_by_id[nid]
        child_ids = children_by_parent.get(nid, [])
        has_rationale = any(
            nodes_by_id[c].branch_type == "rationale" for c in child_ids if c in nodes_by_id
        )
        node_read = node_to_read(node, has_children=bool(child_ids), has_rationale=has_rationale)
        child_entries = [_build_subtree(c) for c in child_ids if c in nodes_by_id]
        return {"node": node_read, "children": child_entries, "depth": depth_by_id[nid]}

    root_children = children_by_parent.get(node_id, [])
    has_rationale_root = any(
        nodes_by_id[c].branch_type == "rationale" for c in root_children if c in nodes_by_id
    )
    root_read = node_to_read(root, has_children=bool(root_children), has_rationale=has_rationale_root)

    return {
        "node": root_read,
        "children": [_build_subtree(c) for c in root_children if c in nodes_by_id],
        "total_nodes": len(nodes_by_id),
    }


async def trace_provenance(
    node_id: uuid.UUID,
    session: AsyncSession,
    max_hops: int = 10,
    as_of: datetime | None = None,
) -> list[dict]:
    """Follow derived_from edges backward from a node to trace its provenance.

    Edge convention: source=derived → target=origin. We follow source_id matches
    outward to target_id (the origin) at each hop.

    as_of: when provided, only follows edges active at that timestamp.

    Returns a list of steps ordered by hop (ascending):
      [{"node": MemoryNodeRead, "relationship": RelationshipRead, "hop": int}]

    Stops when no more derived_from edges are found or max_hops is reached.
    """
    # Verify the starting node exists
    await _fetch_current_node(node_id, session)

    steps: list[dict] = []
    visited: set[uuid.UUID] = {node_id}
    current_id = node_id

    for hop in range(1, max_hops + 1):
        # Look for an active derived_from edge where current node is the source
        stmt = select(MemoryRelationship).where(
            and_(
                MemoryRelationship.source_id == current_id,
                MemoryRelationship.relationship_type == "derived_from",
                _active_edges_filter(as_of),
            )
        )
        result = await session.execute(stmt)
        rel = result.scalars().first()

        if rel is None:
            break

        # Follow the edge to the origin (target)
        origin_id = rel.target_id
        if origin_id in visited:
            break

        origin_node = await _fetch_node_by_id(origin_id, session)
        if origin_node is None:
            break

        visited.add(origin_id)
        origin_read = node_to_read(origin_node, has_children=False, has_rationale=False)
        rel_read = _relationship_to_read(rel, target_stub=origin_node.stub)

        steps.append({"node": origin_read, "relationship": rel_read, "hop": hop})
        current_id = origin_id

    return steps


def _neighbor_role(relationship_type: str, *, current_is_source: bool) -> str:
    """Role of the other endpoint, relative to the node being expanded.

    The role is not collapsed across a multi-hop path. At hop 2 it
    describes the new node relative to the intermediate node, and the
    path keeps every hop so the caller can render the chain.
    """
    rel_type = str(relationship_type)
    if rel_type == "precedes":
        return "successor" if current_is_source else "predecessor"
    if rel_type == "requires":
        return "prerequisite" if current_is_source else "dependent"
    if rel_type == "alternative_to":
        return "alternative"
    # Non-procedural types stay labeled as themselves so a general walk
    # cannot be mistaken for a predecessor or a next step.
    return rel_type


async def find_related(
    node_id: uuid.UUID,
    session: AsyncSession,
    *,
    tenant_id: str,
    max_hops: int = 2,
    relationship_types: list[str] | None = None,
) -> list[dict]:
    """Bounded BFS from ``node_id`` over active edges in ``tenant_id``.

    ``tenant_id`` is required. The starting-node lookup, every edge
    query, and every neighbor hydration are filtered in SQL. A node or
    edge in another tenant is indistinguishable from a missing row.

    ``distance`` counts edges from the start. ``max_hops=2`` returns
    nodes at distance 1 and 2 and does not follow edges out of a node
    already at distance 2. Values below 0 are treated as 0. Values
    above ``_MAX_HOPS_CAP`` (5) are clamped. The start node is distance
    0 and is not a result — callers that need it as the subject of
    guidance load it separately.

    The walk is bidirectional. Each path hop records how it was
    traversed:

    - ``relationship``: the edge
    - ``direction``: ``outgoing`` when the expanded node is the source,
      ``incoming`` when it is the target
    - ``role``: the neighbor's role relative to that expanded node
      (see ``_neighbor_role``), not a label collapsed against the start
    - ``from_id`` / ``to_id``: the expanded node and the neighbor

    ``relationship_types=None`` does not filter. Procedural guidance
    passes ``PROCEDURAL_RELATIONSHIP_TYPES`` so ``related_to`` and
    other general edges stay out of an execution prompt. An empty list
    matches nothing.

    Ordering is contractual. Results are BFS discovery order. At each
    node, edges are expanded in ``(relationship_type, id)`` order. A
    node is emitted once, along the shortest path; a same-length tie
    takes the earlier edge in that order. Further edges to a visited
    node are not returned. Cycles terminate because of the visited set.

    A missing or soft-deleted neighbor ends that branch. The start node
    must be current and not deleted, or this raises
    ``MemoryNotFoundError``.

    Returns a list of ``{"node", "path", "distance"}``.
    """
    max_hops = min(max(max_hops, 0), _MAX_HOPS_CAP)

    await _fetch_current_node(node_id, session, tenant_id=tenant_id)

    if relationship_types is not None and len(relationship_types) == 0:
        return []

    visited: set[uuid.UUID] = {node_id}
    queue: deque[tuple[uuid.UUID, list[dict], int]] = deque()
    queue.append((node_id, [], 0))
    results: list[dict] = []

    while queue:
        current_id, path, distance = queue.popleft()

        if distance >= max_hops:
            continue

        filters = [
            or_(
                MemoryRelationship.source_id == current_id,
                MemoryRelationship.target_id == current_id,
            ),
            MemoryRelationship.tenant_id == tenant_id,
            _active_edges_filter(),
        ]
        if relationship_types is not None:
            filters.append(MemoryRelationship.relationship_type.in_(relationship_types))

        stmt = select(MemoryRelationship).where(and_(*filters))
        rel_result = await session.execute(stmt)
        rels = list(rel_result.scalars().all())
        rels.sort(key=lambda rel: (rel.relationship_type, str(rel.id)))

        for rel in rels:
            current_is_source = rel.source_id == current_id
            neighbor_id = rel.target_id if current_is_source else rel.source_id
            if neighbor_id in visited:
                continue

            visited.add(neighbor_id)
            neighbor_node = await _fetch_node_by_id(neighbor_id, session, tenant_id=tenant_id)
            if neighbor_node is None:
                continue

            neighbor_read = node_to_read(neighbor_node, has_children=False, has_rationale=False)
            # The neighbor's stub belongs to the end it actually sits on.
            # This was inverted in the original (uncalled) implementation of
            # this function and only became visible when #553 started
            # returning these edges through the API.
            rel_read = _relationship_to_read(
                rel,
                source_stub=neighbor_node.stub if rel.source_id == neighbor_id else None,
                target_stub=neighbor_node.stub if rel.target_id == neighbor_id else None,
            )
            hop = {
                "relationship": rel_read,
                "direction": "outgoing" if current_is_source else "incoming",
                "role": _neighbor_role(rel.relationship_type, current_is_source=current_is_source),
                "from_id": current_id,
                "to_id": neighbor_id,
            }
            new_path = [*path, hop]
            results.append({"node": neighbor_read, "path": new_path, "distance": distance + 1})
            queue.append((neighbor_id, new_path, distance + 1))

    return results


def _explicit_entry_step_id(node: MemoryNode) -> uuid.UUID | None:
    """Return ``metadata_.procedure.entry_step_id`` when it is a UUID.

    ``None`` means the field is absent, null, or blank — the caller may
    fall back to the single-entry heuristic. A present value that is
    not a UUID is an error, not an invitation to guess.
    """
    metadata = node.metadata_ or {}
    if not isinstance(metadata, dict):
        return None
    procedure = metadata.get("procedure")
    if not isinstance(procedure, dict) or "entry_step_id" not in procedure:
        return None
    raw = procedure.get("entry_step_id")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    text_id = raw.strip() if isinstance(raw, str) else str(raw)
    try:
        return uuid.UUID(text_id)
    except (ValueError, AttributeError, TypeError) as exc:
        raise EntryStepResolutionError(
            node.id,
            [],
            detail=(
                f"Procedure {node.id} has metadata_.procedure.entry_step_id "
                f"{raw!r}, which is not a UUID. Pass current_step_id explicitly."
            ),
        ) from exc


async def resolve_procedure_entry(
    procedure_id: uuid.UUID,
    session: AsyncSession,
    *,
    tenant_id: str,
) -> uuid.UUID:
    """Resolve the step a caller should pass as ``current_step_id``.

    Uses ``metadata_.procedure.entry_step_id`` when it names a current
    node in ``tenant_id``. When that field is absent, returns the only
    ``procedure_step`` child with no incoming active ``precedes`` edge
    from a live in-tenant source. ``requires`` edges do not count.

    Zero candidates (a cycle, or no steps) and more than one candidate
    both raise ``EntryStepResolutionError`` naming the candidates.
    Nothing is chosen by creation time, UUID order, or a model.
    """
    root = await _fetch_current_node(procedure_id, session, tenant_id=tenant_id)
    explicit = _explicit_entry_step_id(root)
    if explicit is not None:
        await _fetch_current_node(explicit, session, tenant_id=tenant_id)
        return explicit

    steps = await _procedure_steps(procedure_id, session, tenant_id=tenant_id)
    if not steps:
        raise EntryStepResolutionError(
            procedure_id,
            [],
            detail=(
                f"Procedure {procedure_id} has no procedure_step children and no "
                "entry_step_id. Pass current_step_id explicitly."
            ),
        )

    incoming = await _incoming_precedes_targets({step.id for step in steps}, session, tenant_id=tenant_id)
    candidates = sorted((step.id for step in steps if step.id not in incoming), key=str)
    if len(candidates) != 1:
        raise EntryStepResolutionError(procedure_id, candidates)
    return candidates[0]


# -- Internal helpers --


def _relationship_to_read(
    rel: MemoryRelationship,
    source_stub: str | None = None,
    target_stub: str | None = None,
) -> RelationshipRead:
    """Convert a MemoryRelationship ORM instance to a RelationshipRead schema."""
    return RelationshipRead(
        id=rel.id,
        source_id=rel.source_id,
        target_id=rel.target_id,
        relationship_type=rel.relationship_type,
        metadata_=rel.metadata_,
        created_at=rel.created_at,
        created_by=rel.created_by,
        tenant_id=rel.tenant_id,
        valid_from=getattr(rel, "valid_from", None),
        valid_until=getattr(rel, "valid_until", None),
        source_stub=source_stub,
        target_stub=target_stub,
    )


async def _fetch_current_node(
    node_id: uuid.UUID,
    session: AsyncSession,
    *,
    tenant_id: str | None = None,
) -> MemoryNode:
    """Load a memory node by ID, requiring it to be current and not deleted.

    Raises MemoryNotFoundError if missing, superseded, or soft-deleted.
    When ``tenant_id`` is provided, the lookup is also scoped to that
    tenant -- a cross-tenant match is indistinguishable from a missing
    row. Pass ``None`` (the default) to skip the tenant check in
    callers that have not yet been wired for tenant isolation.
    """
    conditions = [
        MemoryNode.id == node_id,
        MemoryNode.is_current.is_(True),
        MemoryNode.deleted_at.is_(None),
    ]
    if tenant_id is not None:
        conditions.append(MemoryNode.tenant_id == tenant_id)
    stmt = select(MemoryNode).where(and_(*conditions))
    result = await session.execute(stmt)
    node = result.scalar_one_or_none()
    if node is None:
        raise MemoryNotFoundError(node_id)
    return node


async def _fetch_node_by_id(
    node_id: uuid.UUID,
    session: AsyncSession,
    *,
    tenant_id: str | None = None,
) -> MemoryNode | None:
    """Load a memory node by ID regardless of is_current status, excluding deleted.

    Returns None for missing or soft-deleted nodes. Used by traversal helpers
    where hitting a deleted memory should end the walk rather than raise.

    ``tenant_id`` is optional on purpose. ``find_related`` always passes it.
    ``trace_provenance`` does not: that walk is unchanged by this work and
    still relies on the caller's post-filter. New call sites should pass it.
    """
    conditions = [
        MemoryNode.id == node_id,
        MemoryNode.deleted_at.is_(None),
    ]
    if tenant_id is not None:
        conditions.append(MemoryNode.tenant_id == tenant_id)
    stmt = select(MemoryNode).where(*conditions)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def _procedure_steps(
    procedure_id: uuid.UUID,
    session: AsyncSession,
    *,
    tenant_id: str,
) -> list[MemoryNode]:
    """Current, non-deleted ``procedure_step`` children of a procedure root."""
    stmt = select(MemoryNode).where(
        MemoryNode.parent_id == procedure_id,
        MemoryNode.tenant_id == tenant_id,
        MemoryNode.is_current.is_(True),
        MemoryNode.deleted_at.is_(None),
        MemoryNode.branch_type == "procedure_step",
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def _incoming_precedes_targets(
    step_ids: set[uuid.UUID],
    session: AsyncSession,
    *,
    tenant_id: str,
) -> set[uuid.UUID]:
    """Step ids that are the target of a live in-tenant ``precedes`` edge.

    The source must itself be a current, non-deleted node in the same
    tenant. A dangling or cross-tenant predecessor does not disqualify
    a step from being the entry.
    """
    if not step_ids:
        return set()
    alive_sources = select(MemoryNode.id).where(
        MemoryNode.tenant_id == tenant_id,
        MemoryNode.deleted_at.is_(None),
        MemoryNode.is_current.is_(True),
    )
    stmt = select(MemoryRelationship.target_id).where(
        MemoryRelationship.target_id.in_(step_ids),
        MemoryRelationship.relationship_type == "precedes",
        MemoryRelationship.tenant_id == tenant_id,
        MemoryRelationship.source_id.in_(alive_sources),
        _active_edges_filter(),
    )
    result = await session.execute(stmt)
    return set(result.scalars().all())


async def _fetch_both_nodes(
    source_id: uuid.UUID,
    target_id: uuid.UUID,
    session: AsyncSession,
) -> tuple[MemoryNode, MemoryNode]:
    """Load source and target nodes together; both must be current and not deleted."""
    stmt = select(MemoryNode).where(
        and_(
            MemoryNode.id.in_([source_id, target_id]),
            MemoryNode.is_current.is_(True),
            MemoryNode.deleted_at.is_(None),
        )
    )
    result = await session.execute(stmt)
    nodes = {n.id: n for n in result.scalars().all()}

    if source_id not in nodes:
        raise MemoryNotFoundError(source_id)
    if target_id not in nodes:
        raise MemoryNotFoundError(target_id)

    return nodes[source_id], nodes[target_id]


async def _load_stubs(
    node_ids: set[uuid.UUID],
    session: AsyncSession,
    *,
    tenant_id: str | None = None,
) -> dict[uuid.UUID, str]:
    """Return a mapping of node_id -> stub for the given IDs (excluding deleted).

    When ``tenant_id`` is provided, rows outside that tenant are filtered
    out -- a cross-tenant neighbor is invisible. Pass ``None`` (default)
    in callers that have not yet been tenant-wired.
    """
    if not node_ids:
        return {}
    conditions = [
        MemoryNode.id.in_(node_ids),
        MemoryNode.deleted_at.is_(None),
    ]
    if tenant_id is not None:
        conditions.append(MemoryNode.tenant_id == tenant_id)
    stmt = select(MemoryNode.id, MemoryNode.stub).where(*conditions)
    result = await session.execute(stmt)
    return {row.id: row.stub for row in result.all()}


async def _alive_node_ids(
    node_ids: set[uuid.UUID],
    session: AsyncSession,
    *,
    tenant_id: str | None = None,
) -> set[uuid.UUID]:
    """Return the subset of node_ids that exist and are not deleted.

    Used by graph queries to drop edges that reference deleted memories.
    Edges to deleted memories are filtered out of relationship results so
    callers don't see broken pointers. When ``tenant_id`` is provided,
    nodes outside that tenant are also excluded so cross-tenant neighbors
    don't slip through the alive-check.
    """
    if not node_ids:
        return set()
    conditions = [
        MemoryNode.id.in_(node_ids),
        MemoryNode.deleted_at.is_(None),
    ]
    if tenant_id is not None:
        conditions.append(MemoryNode.tenant_id == tenant_id)
    stmt = select(MemoryNode.id).where(*conditions)
    result = await session.execute(stmt)
    return {row[0] for row in result.all()}
