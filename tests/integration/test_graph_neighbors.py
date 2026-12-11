"""PostgreSQL integration coverage for bounded graph-neighbor collection."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.memory import MemoryNode, MemoryRelationship
from memoryhub_core.models.schemas import (
    ContentType,
    MemoryNodeCreate,
    MemoryScope,
    RelationshipCreate,
    RelationshipType,
)
from memoryhub_core.services.graph import collect_graph_neighbors, create_relationship
from memoryhub_core.services.memory import create_memory as _svc_create_memory

pytestmark = pytest.mark.integration

_TENANT_A = "tenant_graph_neighbors_a"
_TENANT_B = "tenant_graph_neighbors_b"


async def _node(session, embedding_service, *, tenant_id, content):
    node, _ = await _svc_create_memory(
        MemoryNodeCreate(
            content=content,
            scope=MemoryScope.USER,
            owner_id="graph-neighbor-test",
            content_type=ContentType.KNOWLEDGE,
        ),
        session,
        embedding_service,
        tenant_id=tenant_id,
        skip_curation=True,
    )
    return node


async def _edge(session, source_id, target_id, relationship_type, *, tenant_id):
    """Insert an edge directly when a malformed tenant boundary is under test."""
    now = datetime.now(UTC)
    edge = MemoryRelationship(
        id=uuid.uuid4(),
        source_id=source_id,
        target_id=target_id,
        relationship_type=relationship_type,
        created_by="graph-neighbor-test",
        tenant_id=tenant_id,
        metadata_={},
        valid_from=now,
        created_at=now,
    )
    session.add(edge)
    await session.commit()
    return edge


@pytest.mark.asyncio
async def test_neighbor_walk_returns_minimum_hops_and_caps_depth(
    async_session: AsyncSession,
    embedding_service,
):
    seed = await _node(async_session, embedding_service, tenant_id=_TENANT_A, content="graph seed")
    first = await _node(async_session, embedding_service, tenant_id=_TENANT_A, content="first neighbor")
    second = await _node(async_session, embedding_service, tenant_id=_TENANT_A, content="second neighbor")
    third = await _node(async_session, embedding_service, tenant_id=_TENANT_A, content="third neighbor")
    fourth = await _node(async_session, embedding_service, tenant_id=_TENANT_A, content="fourth neighbor")
    fifth = await _node(async_session, embedding_service, tenant_id=_TENANT_A, content="fifth neighbor")
    aside = await _node(async_session, embedding_service, tenant_id=_TENANT_A, content="related aside")
    deleted = await _node(async_session, embedding_service, tenant_id=_TENANT_A, content="deleted neighbor")
    beyond_deleted = await _node(
        async_session, embedding_service, tenant_id=_TENANT_A, content="behind deleted neighbor"
    )
    foreign = await _node(async_session, embedding_service, tenant_id=_TENANT_B, content="foreign neighbor")

    for source, target in (
        (seed, first),
        (first, second),
        (seed, second),  # The shortest path to second is one hop.
        (second, third),
        (third, fourth),
        (fourth, fifth),  # Fifth is four hops away and exceeds the hard cap.
    ):
        await create_relationship(
            RelationshipCreate(
                source_id=source.id,
                target_id=target.id,
                relationship_type=RelationshipType.precedes,
                created_by="graph-neighbor-test",
            ),
            async_session,
        )

    await create_relationship(
        RelationshipCreate(
            source_id=seed.id,
            target_id=aside.id,
            relationship_type=RelationshipType.related_to,
            created_by="graph-neighbor-test",
        ),
        async_session,
    )
    await _edge(async_session, seed.id, foreign.id, "precedes", tenant_id=_TENANT_A)
    await create_relationship(
        RelationshipCreate(
            source_id=seed.id,
            target_id=deleted.id,
            relationship_type=RelationshipType.precedes,
            created_by="graph-neighbor-test",
        ),
        async_session,
    )
    await create_relationship(
        RelationshipCreate(
            source_id=deleted.id,
            target_id=beyond_deleted.id,
            relationship_type=RelationshipType.precedes,
            created_by="graph-neighbor-test",
        ),
        async_session,
    )
    await async_session.execute(
        update(MemoryNode).where(MemoryNode.id == deleted.id).values(deleted_at=datetime.now(UTC))
    )
    await async_session.commit()

    neighbors = await collect_graph_neighbors(
        [seed.id],
        async_session,
        tenant_id=_TENANT_A,
        max_depth=20,
        relationship_types=[RelationshipType.precedes.value],
    )

    assert neighbors == {
        first.id: 1,
        second.id: 1,
        third.id: 2,
        fourth.id: 3,
    }
    assert seed.id not in neighbors
    assert fifth.id not in neighbors
    assert aside.id not in neighbors
    assert deleted.id not in neighbors
    assert beyond_deleted.id not in neighbors
    assert foreign.id not in neighbors

    related_only = await collect_graph_neighbors(
        [seed.id],
        async_session,
        tenant_id=_TENANT_A,
        max_depth=1,
        relationship_types=[RelationshipType.related_to.value],
    )
    assert related_only == {aside.id: 1}


@pytest.mark.asyncio
async def test_neighbor_walk_uses_temporal_edge_window(async_session: AsyncSession, embedding_service):
    seed = await _node(async_session, embedding_service, tenant_id=_TENANT_A, content="temporal seed")
    neighbor = await _node(async_session, embedding_service, tenant_id=_TENANT_A, content="temporal neighbor")
    now = datetime.now(UTC)
    as_of = now - timedelta(days=1)
    await _edge(async_session, seed.id, neighbor.id, "precedes", tenant_id=_TENANT_A)
    await async_session.execute(
        update(MemoryRelationship)
        .where(MemoryRelationship.source_id == seed.id)
        .values(
            valid_from=as_of - timedelta(hours=1),
            valid_until=as_of + timedelta(hours=1),
        )
    )
    await async_session.commit()

    historical = await collect_graph_neighbors(
        [seed.id], async_session, tenant_id=_TENANT_A, as_of=as_of
    )
    current = await collect_graph_neighbors([seed.id], async_session, tenant_id=_TENANT_A)

    assert historical == {neighbor.id: 1}
    assert current == {}
