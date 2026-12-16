"""Database-backed coverage for temporal search filtering."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.schemas import MemoryNodeCreate, MemoryScope
from memoryhub_core.services.embeddings import MockEmbeddingService
from memoryhub_core.services.memory import (
    create_memory as _svc_create_memory,
)
from memoryhub_core.services.memory import (
    search_memories as _svc_search_memories,
)

pytestmark = pytest.mark.integration

_TENANT_ID = "default"


async def test_current_search_excludes_expired_memories(
    async_session: AsyncSession,
    embedding_service: MockEmbeddingService,
) -> None:
    """The current temporal filter excludes expired rows in PostgreSQL search."""
    # Search compares relevant_until with PostgreSQL's clock. Use that same
    # clock here so host-to-container clock skew cannot turn the expired row
    # into a future row from the database's point of view.
    now = await async_session.scalar(select(func.now()))
    assert now is not None
    expired, _ = await _svc_create_memory(
        MemoryNodeCreate(
            content="The project release planning deadline is next Friday.",
            scope=MemoryScope.USER,
            owner_id="temporal-search-user",
            relevant_until=now - timedelta(minutes=1),
        ),
        async_session,
        embedding_service,
        tenant_id=_TENANT_ID,
        skip_curation=True,
    )
    current, _ = await _svc_create_memory(
        MemoryNodeCreate(
            content="The project release planning deadline is next month.",
            scope=MemoryScope.USER,
            owner_id="temporal-search-user",
            relevant_until=now + timedelta(days=30),
        ),
        async_session,
        embedding_service,
        tenant_id=_TENANT_ID,
        skip_curation=True,
    )

    results = await _svc_search_memories(
        "project release planning deadline",
        async_session,
        embedding_service,
        tenant_id=_TENANT_ID,
        scope="user",
        owner_id="temporal-search-user",
        temporal_status="current",
        weight_threshold=0.0,
    )

    result_ids = {node.id for node, _score in results}
    assert current.id in result_ids
    assert expired.id not in result_ids
