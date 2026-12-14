"""Shared paginated human memory selection and aggregate queries."""

import uuid
from collections import Counter
from datetime import datetime, timedelta

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.contradiction import ContradictionReport
from memoryhub_core.models.memory import MemoryNode, MemoryRelationship
from memoryhub_core.queries.filters import (
    MemoryFilters,
    base_conditions,
    browse_conditions,
    has_children,
    has_contradictions,
    memory_writer,
)


async def timeline_points(
    db: AsyncSession, access: Access, filters: MemoryFilters, *,
    field: str, days: int, limit: int, now: datetime,
) -> tuple[int, datetime | None, list[MemoryNode]]:
    """The browser's authorized selection as dated points, newest first."""
    column = MemoryNode.created_at if field == "created" else MemoryNode.updated_at
    where = browse_conditions(access, filters)
    if days:
        where.append(column >= now - timedelta(days=days))
    total, first = (await db.execute(
        select(func.count(), func.min(column)).select_from(MemoryNode).where(*where)
    )).one()
    nodes = (await db.execute(
        select(MemoryNode).where(*where).order_by(column.desc(), MemoryNode.id).limit(limit)
    )).scalars().all()
    return total, first, nodes


async def browse_page(
    db: AsyncSession, access: Access, query: MemoryFilters, *, sort="updated", order="desc", page=1, per_page=20,
    query_embedding: list[float] | None = None,
):
    tenant = access.principal.tenant_id
    filters = browse_conditions(access, query)
    semantic = bool(query.q and query.mode == "semantic")
    if semantic and query_embedding is None:
        raise ValueError("Semantic search needs an embedding")
    search_mode = "semantic" if semantic else "none" if not query.q else query.mode
    total = (await db.execute(select(func.count()).select_from(MemoryNode).where(*filters))).scalar_one()
    sort_col = {
        "updated": MemoryNode.updated_at,
        "created": MemoryNode.created_at,
        "weight": MemoryNode.weight,
        "relevance": MemoryNode.updated_at,
    }[sort]
    ordered = sort_col.asc() if order == "asc" else sort_col.desc()
    if semantic:
        distance = MemoryNode.embedding.cosine_distance(query_embedding)
        stmt = select(MemoryNode, distance.label("distance")).where(*filters)
        stmt = stmt.order_by(distance.asc(), MemoryNode.id)
        rows = (await db.execute(stmt.offset((page - 1) * per_page).limit(per_page))).all()
        memories = [row[0] for row in rows]
        scores = {row[0].id: round(1 - float(row[1]), 4) for row in rows}
    else:
        stmt = select(MemoryNode).where(*filters).order_by(ordered, MemoryNode.id)
        memories = (await db.execute(stmt.offset((page - 1) * per_page).limit(per_page))).scalars().all()
        scores = {}
    memories = [
        memory
        for memory in memories
        if memory.tenant_id == tenant
        and (
            access.can_read(memory)
            if access.principal.role == "admin"
            else access.can_see_content(memory)
            or (query.tab == "deleted" and access.can_see_deleted_metadata(memory))
        )
    ]
    ids = [memory.id for memory in memories]
    branch_counts: dict[uuid.UUID, Counter] = {}
    report_counts: dict[uuid.UUID, int] = {}
    entities_by_memory: dict[uuid.UUID, list[dict]] = {}
    if ids:
        children = (
            await db.execute(
                select(MemoryNode.parent_id, MemoryNode.branch_type).where(
                    MemoryNode.parent_id.in_(ids),
                    MemoryNode.tenant_id == tenant,
                    MemoryNode.deleted_at.is_(None),
                    MemoryNode.is_current.is_(True),
                    access.clause(),
                )
            )
        ).all()
        for parent_id, branch in children:
            branch_counts.setdefault(parent_id, Counter())[branch or "other"] += 1
        reports = (
            await db.execute(
                select(ContradictionReport.memory_id, func.count())
                .where(
                    ContradictionReport.memory_id.in_(ids),
                    ContradictionReport.tenant_id == tenant,
                    ContradictionReport.resolved.is_(False),
                )
                .group_by(ContradictionReport.memory_id)
            )
        ).all()
        report_counts = dict(reports)
        # Entity names are content. The selected source memory is already
        # authorized, and a redacted Admin row gets no linked entity names.
        content_ids = [memory.id for memory in memories if access.can_see_content(memory)]
        if content_ids:
            entity_node = aliased(MemoryNode)
            entity_rows = (
                await db.execute(
                    select(
                        MemoryRelationship.source_id,
                        entity_node.id,
                        entity_node.content,
                        entity_node.branch_type,
                    )
                    .join(entity_node, entity_node.id == MemoryRelationship.target_id)
                    .where(
                        MemoryRelationship.source_id.in_(content_ids),
                        MemoryRelationship.tenant_id == tenant,
                        MemoryRelationship.relationship_type == "mentions",
                        MemoryRelationship.valid_until.is_(None),
                        entity_node.tenant_id == tenant,
                        entity_node.scope == "entity",
                        entity_node.status == "active",
                        entity_node.is_current.is_(True),
                        entity_node.deleted_at.is_(None),
                    )
                )
            ).all()
            for source_id, entity_id, name, kind in entity_rows:
                entities_by_memory.setdefault(source_id, []).append(
                    {
                        "id": str(entity_id),
                        "name": name,
                        "type": (kind or "").removeprefix("entity:"),
                    }
                )
    return total, memories, branch_counts, report_counts, entities_by_memory, search_mode, scores


async def near_duplicate_scores(db: AsyncSession, access: Access, ids: list[uuid.UUID]) -> dict[uuid.UUID, float]:
    """Score current, visible neighbours for one browser page in a single query.

    The same 0.80 cosine threshold as the write-time curation check is used.
    Hidden candidates cannot affect the result, including for admins.
    """
    if not ids:
        return {}
    source = aliased(MemoryNode)
    candidate = aliased(MemoryNode)
    distance = candidate.embedding.cosine_distance(source.embedding)
    statement = (
        select(source.id, func.max(1 - distance))
        .join(candidate, and_(
            candidate.tenant_id == source.tenant_id,
            candidate.scope == source.scope,
            candidate.scope_id.is_not_distinct_from(source.scope_id),
            candidate.owner_id == source.owner_id,
            candidate.logical_id != source.logical_id,
            candidate.is_current.is_(True),
            candidate.deleted_at.is_(None),
            candidate.status == "active",
            candidate.embedding.is_not(None),
            access.live_content_clause(candidate),
            distance <= 0.20,
        ))
        .where(
            source.id.in_(ids),
            source.tenant_id == access.principal.tenant_id,
            source.embedding.is_not(None),
            access.live_content_clause(source),
        )
        .group_by(source.id)
    )
    return {memory_id: round(float(score), 4) for memory_id, score in (await db.execute(statement)).all()}


async def browse_facets(db: AsyncSession, access: Access):
    tenant = access.principal.tenant_id
    base = base_conditions(access)
    tabs = {}
    for name, condition in (
        ("current", (MemoryNode.deleted_at.is_(None), MemoryNode.is_current.is_(True), MemoryNode.status == "active")),
        ("all", (MemoryNode.deleted_at.is_(None),)),
        ("quarantined", (MemoryNode.deleted_at.is_(None), MemoryNode.status == "quarantined")),
        ("deleted", (MemoryNode.deleted_at.is_not(None),)),
    ):
        if access.principal.role == "user" and name == "quarantined":
            tabs[name] = 0
        elif access.principal.role == "user" and name == "deleted":
            stmt = select(func.count()).select_from(MemoryNode).where(access.deleted_metadata_clause())
            tabs[name] = (await db.execute(stmt)).scalar_one()
        else:
            stmt = select(func.count()).select_from(MemoryNode).where(*base, *condition)
            tabs[name] = (await db.execute(stmt)).scalar_one()
    facets = {"writers": []}
    for name, column, extra in (
        ("scopes", MemoryNode.scope, ()),
        # Memories per person is individual activity: not an admin facet (#667).
        *((("writers", memory_writer(), ()),) if access.sees_individual_activity else ()),
        ("projects", MemoryNode.scope_id, (MemoryNode.scope == "project",)),
    ):
        rows = (
            await db.execute(
                select(column, func.count())
                .select_from(MemoryNode)
                .where(
                    *base,
                    MemoryNode.deleted_at.is_(None),
                    *extra,
                )
                .group_by(column)
            )
        ).all()
        facets[name] = [{"value": value, "count": count} for value, count in rows if value is not None]
    facets["domains"] = []
    # These counts describe only authorized memories. Domain values are
    # content metadata and must exclude Admin's redacted personal rows.
    domain_rows = (
        select(func.unnest(MemoryNode.domains).label("value"))
        .where(
            *base,
            MemoryNode.deleted_at.is_(None),
            access.live_content_clause(),
        )
        .subquery()
    )
    domains = (
        await db.execute(
            select(domain_rows.c.value, func.count()).select_from(domain_rows).group_by(domain_rows.c.value)
        )
    ).all()
    facets["domains"] = [{"value": value, "count": count} for value, count in domains if value]
    contradicted = (
        await db.execute(
            select(func.count())
            .select_from(MemoryNode)
            .where(
                *base,
                # The same content predicate as the "contradicted" filter, so
                # the facet count equals the filtered total.
                access.live_content_clause(),
                has_contradictions(tenant),
            )
        )
    ).scalar_one()
    has_branches = (
        await db.execute(
            select(func.count())
            .select_from(MemoryNode)
            .where(
                *base,
                MemoryNode.deleted_at.is_(None),
                has_children(access),
            )
        )
    ).scalar_one()
    facets["flags"] = {"contradicted": contradicted, "has_branches": has_branches, "near_duplicate": None}
    return tabs, facets
