"""PostgreSQL integration coverage for high-priority memory database workflows."""

import math
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.memory import MemoryNode, MemoryRelationship
from memoryhub_core.models.reconciliation import ReconciliationDecision
from memoryhub_core.models.schemas import (
    ContentType,
    MemoryNodeCreate,
    MemoryScope,
)
from memoryhub_core.services.graduation import graduate_memory
from memoryhub_core.services.memory import create_memory
from memoryhub_core.services.persona import (
    compile_persona_synopsis,
    get_persona_status,
    mark_synopsis_stale,
)
from memoryhub_core.services.promotion import promote_memory
from memoryhub_core.services.reconciliation import (
    ExtractionCandidate,
    reconcile_candidate,
)

pytestmark = pytest.mark.integration

_TENANT = "tenant_database_workflows"
_OWNER = "database-workflow-user"
_PROJECT = "database-workflow-project"


class _ControlledEmbeddingService:
    """Return explicit vectors so PostgreSQL, not embedding heuristics, sets scores."""

    max_tokens = 8192

    def __init__(self, vectors: dict[str, list[float]] | None = None):
        self.vectors = vectors or {}

    async def embed(self, text: str) -> list[float]:
        return self.vectors.get(text, [1.0] + [0.0] * 383)

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [await self.embed(text) for text in texts]


def _unit_vector_with_cosine(score: float) -> list[float]:
    """Build a unit vector whose cosine similarity to [1, 0, ...] is score."""
    return [score, math.sqrt(1.0 - score**2)] + [0.0] * 382


async def _create_node(
    session: AsyncSession,
    embedding_service,
    *,
    content: str,
    owner_id: str = _OWNER,
    tenant_id: str = _TENANT,
    scope: MemoryScope = MemoryScope.USER,
    scope_id: str | None = None,
    source: str = "agent",
    content_type: ContentType = ContentType.EXPERIENTIAL,
    domains: list[str] | None = None,
    metadata: dict | None = None,
):
    node, _ = await create_memory(
        MemoryNodeCreate(
            content=content,
            scope=scope,
            owner_id=owner_id,
            scope_id=scope_id,
            source=source,
            content_type=content_type,
            domains=domains,
            metadata=metadata,
        ),
        session,
        embedding_service,
        tenant_id=tenant_id,
        skip_curation=True,
    )
    assert node is not None
    return node


@pytest.mark.parametrize(
    ("score", "expected_action", "expected_reason", "expected_tiebreaker"),
    [
        (0.981, "skip", "exact_duplicate", False),
        (0.979, "create", "tiebreaker_different", True),
        (0.801, "create", "tiebreaker_different", True),
        (0.799, "create", "no_similar_memory", False),
    ],
)
@pytest.mark.asyncio
async def test_reconciliation_thresholds_use_real_pgvector_scores(
    async_session: AsyncSession,
    score: float,
    expected_action: str,
    expected_reason: str,
    expected_tiebreaker: bool,
):
    """Exercise both reconciliation boundaries with real PostgreSQL vector distance."""
    existing_text = "existing threshold candidate"
    candidate_text = f"candidate at similarity {score}"
    candidate_vector = _unit_vector_with_cosine(score)
    embedding_service = _ControlledEmbeddingService({candidate_text: candidate_vector})
    existing = await _create_node(
        async_session,
        embedding_service,
        content=existing_text,
        source="dreaming",
        content_type=ContentType.EXPERIENTIAL,
        domains=["database"],
    )

    measured = await async_session.scalar(
        select(1.0 - MemoryNode.embedding.cosine_distance(candidate_vector)).where(
            MemoryNode.id == existing.id
        )
    )
    assert measured == pytest.approx(score, abs=0.001)

    tiebreaker_calls: list[tuple[str, str]] = []

    async def different_memories(candidate: str, current: str) -> str:
        tiebreaker_calls.append((candidate, current))
        return "different"

    result = await reconcile_candidate(
        ExtractionCandidate(
            content=candidate_text,
            content_type=ContentType.EXPERIENTIAL.value,
            domains=["database"],
        ),
        _OWNER,
        MemoryScope.USER.value,
        None,
        async_session,
        embedding_service,
        tenant_id=_TENANT,
        extraction_run_id=f"threshold-{score}",
        tiebreaker_fn=different_memories,
    )

    assert result.action == expected_action
    assert result.reason == expected_reason
    assert result.nearest_match_id == (existing.id if score >= 0.80 else None)
    if score >= 0.80:
        assert result.similarity_score == pytest.approx(score, abs=0.001)
    else:
        assert result.similarity_score is None
    assert bool(tiebreaker_calls) is expected_tiebreaker
    if expected_tiebreaker:
        assert tiebreaker_calls[0][0] == candidate_text
        assert tiebreaker_calls[0][1] == existing.stub
        assert result.tiebreaker_verdict == "different"
        assert result.content_type_match is True
        assert result.domain_match is True
    else:
        assert result.tiebreaker_verdict is None

    decisions = (
        await async_session.execute(
            select(ReconciliationDecision).where(
                ReconciliationDecision.extraction_run_id == f"threshold-{score}"
            )
        )
    ).scalars().all()
    assert len(decisions) == 1
    assert decisions[0].action == expected_action
    assert decisions[0].reason == expected_reason
    if score >= 0.80:
        assert decisions[0].similarity_score == pytest.approx(score, abs=0.001)


@pytest.mark.asyncio
async def test_graduation_persists_derived_from_relationship(
    async_session: AsyncSession,
    embedding_service,
):
    source = await _create_node(
        async_session,
        embedding_service,
        content="The service recovers after a worker restart.",
        content_type=ContentType.EXPERIENTIAL,
    )

    graduated = await graduate_memory(
        source.id,
        async_session,
        embedding_service,
        tenant_id=_TENANT,
        graduated_by="reviewer-user",
        reviewer_note="Confirmed in production recovery drills.",
    )

    relationship = (
        await async_session.execute(
            select(MemoryRelationship).where(
                MemoryRelationship.source_id == graduated.id,
                MemoryRelationship.target_id == source.id,
                MemoryRelationship.tenant_id == _TENANT,
            )
        )
    ).scalar_one()
    assert graduated.content_type == ContentType.KNOWLEDGE.value
    assert graduated.content == source.content
    assert relationship.relationship_type == "derived_from"


@pytest.mark.asyncio
async def test_promotion_persists_derived_from_relationship(
    async_session: AsyncSession,
    embedding_service,
):
    source = await _create_node(
        async_session,
        embedding_service,
        content="Use a bounded retry policy for transient database errors.",
        content_type=ContentType.KNOWLEDGE,
    )

    promoted = await promote_memory(
        source.id,
        MemoryScope.PROJECT.value,
        async_session,
        embedding_service,
        tenant_id=_TENANT,
        promoted_by="project-curator",
        target_scope_id=_PROJECT,
        project_id=_PROJECT,
    )

    relationship = (
        await async_session.execute(
            select(MemoryRelationship).where(
                MemoryRelationship.source_id == promoted.id,
                MemoryRelationship.target_id == source.id,
                MemoryRelationship.tenant_id == _TENANT,
            )
        )
    ).scalar_one()
    assert promoted.scope == MemoryScope.PROJECT.value
    assert promoted.scope_id == _PROJECT
    assert promoted.content == source.content
    assert relationship.relationship_type == "derived_from"


@pytest.mark.asyncio
async def test_persona_compilation_filters_database_rows_and_persists_provenance(
    async_session: AsyncSession,
    embedding_service,
    monkeypatch,
):
    fact = await _create_node(
        async_session,
        embedding_service,
        content="Keeps deployment changes small and reversible.",
        scope_id=_PROJECT,
        source="dreaming",
        content_type=ContentType.BEHAVIORAL,
        metadata={"extraction": {"channel": "conversation"}},
    )
    wrong_project = await _create_node(
        async_session,
        embedding_service,
        content="Fact from a different project.",
        scope_id="another-project",
        source="dreaming",
        content_type=ContentType.BEHAVIORAL,
    )
    wrong_owner = await _create_node(
        async_session,
        embedding_service,
        content="Fact owned by someone else.",
        owner_id="different-user",
        scope_id=_PROJECT,
        source="dreaming",
        content_type=ContentType.BEHAVIORAL,
    )
    wrong_tenant = await _create_node(
        async_session,
        embedding_service,
        content="Fact from a different tenant.",
        tenant_id="another-tenant",
        scope_id=_PROJECT,
        source="dreaming",
        content_type=ContentType.BEHAVIORAL,
    )
    wrong_source = await _create_node(
        async_session,
        embedding_service,
        content="Fact that was not created by dreaming.",
        scope_id=_PROJECT,
        source="agent",
        content_type=ContentType.BEHAVIORAL,
    )
    wrong_type = await _create_node(
        async_session,
        embedding_service,
        content="Experiential rather than behavioral.",
        scope_id=_PROJECT,
        source="dreaming",
        content_type=ContentType.EXPERIENTIAL,
    )
    non_current = await _create_node(
        async_session,
        embedding_service,
        content="A superseded behavioral fact.",
        scope_id=_PROJECT,
        source="dreaming",
        content_type=ContentType.BEHAVIORAL,
    )
    deleted = await _create_node(
        async_session,
        embedding_service,
        content="A soft-deleted behavioral fact.",
        scope_id=_PROJECT,
        source="dreaming",
        content_type=ContentType.BEHAVIORAL,
    )
    quarantined = await _create_node(
        async_session,
        embedding_service,
        content="A quarantined behavioral fact.",
        scope_id=_PROJECT,
        source="dreaming",
        content_type=ContentType.BEHAVIORAL,
    )
    await async_session.execute(
        update(MemoryNode)
        .where(MemoryNode.id == non_current.id)
        .values(is_current=False)
    )
    await async_session.execute(
        update(MemoryNode)
        .where(MemoryNode.id == deleted.id)
        .values(deleted_at=func.now())
    )
    await async_session.execute(
        update(MemoryNode)
        .where(MemoryNode.id == quarantined.id)
        .values(status="quarantined")
    )
    await async_session.commit()

    llm_inputs: list[tuple[list[dict], list[dict]]] = []

    async def synthesize(facts: list[dict], pins: list[dict], **_kwargs) -> str:
        llm_inputs.append((facts, pins))
        return "## Preferences\n- Keeps changes small and reversible.\n"

    monkeypatch.setattr(
        "memoryhub_core.services.persona._call_synopsis_llm",
        synthesize,
    )

    compiled = await compile_persona_synopsis(
        _OWNER,
        _TENANT,
        async_session,
        project_id=_PROJECT,
        model="integration-test-synopsis",
        url="http://unused.invalid",
        embedding_service=embedding_service,
    )

    assert compiled["source_fact_count"] == 1
    assert compiled["pin_count"] == 0
    assert len(llm_inputs) == 1
    assert [item["id"] for item in llm_inputs[0][0]] == [str(fact.id)]
    assert llm_inputs[0][1] == []

    synopsis_id = uuid.UUID(compiled["synopsis_id"])
    synopsis = await async_session.get(MemoryNode, synopsis_id)
    assert synopsis is not None
    assert synopsis.metadata_ == {
        "source_fact_count": 1,
        "pin_count": 0,
        "stale": False,
    }
    provenance = (
        await async_session.execute(
            select(MemoryRelationship).where(
                MemoryRelationship.source_id == synopsis_id,
                MemoryRelationship.relationship_type == "derived_from",
                MemoryRelationship.tenant_id == _TENANT,
            )
        )
    ).scalars().all()
    assert [(edge.target_id) for edge in provenance] == [fact.id]
    assert wrong_project.id not in {edge.target_id for edge in provenance}
    assert wrong_owner.id not in {edge.target_id for edge in provenance}
    assert wrong_tenant.id not in {edge.target_id for edge in provenance}
    assert wrong_source.id not in {edge.target_id for edge in provenance}
    assert wrong_type.id not in {edge.target_id for edge in provenance}
    assert non_current.id not in {edge.target_id for edge in provenance}
    assert deleted.id not in {edge.target_id for edge in provenance}
    assert quarantined.id not in {edge.target_id for edge in provenance}

    status = await get_persona_status(
        _OWNER,
        _TENANT,
        async_session,
        project_id=_PROJECT,
    )
    assert status["has_synopsis"] is True
    assert status["is_stale"] is False
    assert status["source_fact_count"] == 1
    assert status["compiled_fact_count"] == 1

    # Seed pin rows directly to exercise PostgreSQL selection filters without
    # routing through add_user_pin, whose current content_type value is outside
    # the memory_nodes check constraint.
    now = datetime.now(UTC)
    pin_id = uuid.uuid4()
    async_session.add(
        MemoryNode(
            id=pin_id,
            logical_id=pin_id,
            content="Always keep customer data out of logs.",
            stub="Always keep customer data out of logs.",
            scope=MemoryScope.USER.value,
            scope_id=_PROJECT,
            owner_id=_OWNER,
            tenant_id=_TENANT,
            weight=0.9,
            branch_type="persona_pin",
            content_type=ContentType.EXPERIENTIAL.value,
            source="user",
            status="active",
            is_current=True,
            version=1,
            parent_id=synopsis_id,
            metadata_={"user_declared": True},
            created_at=now,
            updated_at=now,
        )
    )
    wrong_parent_pin_id = uuid.uuid4()
    async_session.add(
        MemoryNode(
            id=wrong_parent_pin_id,
            logical_id=wrong_parent_pin_id,
            content="Pin attached to a different parent.",
            stub="Pin attached to a different parent.",
            scope=MemoryScope.USER.value,
            scope_id=_PROJECT,
            owner_id=_OWNER,
            tenant_id=_TENANT,
            weight=0.9,
            branch_type="persona_pin",
            content_type=ContentType.EXPERIENTIAL.value,
            source="user",
            status="active",
            is_current=True,
            version=1,
            parent_id=wrong_project.id,
            metadata_={"user_declared": True},
            created_at=now,
            updated_at=now,
        )
    )
    wrong_branch_pin_id = uuid.uuid4()
    async_session.add(
        MemoryNode(
            id=wrong_branch_pin_id,
            logical_id=wrong_branch_pin_id,
            content="Evidence branch, not a persona pin.",
            stub="Evidence branch, not a persona pin.",
            scope=MemoryScope.USER.value,
            scope_id=_PROJECT,
            owner_id=_OWNER,
            tenant_id=_TENANT,
            weight=0.9,
            branch_type="evidence",
            content_type=ContentType.EXPERIENTIAL.value,
            source="user",
            status="active",
            is_current=True,
            version=1,
            parent_id=synopsis_id,
            metadata_={"user_declared": True},
            created_at=now,
            updated_at=now,
        )
    )
    await async_session.commit()

    recompiled = await compile_persona_synopsis(
        _OWNER,
        _TENANT,
        async_session,
        project_id=_PROJECT,
        model="integration-test-synopsis",
        url="http://unused.invalid",
        embedding_service=embedding_service,
    )
    assert recompiled["version"] == 2
    assert recompiled["previous_synopsis_id"] == str(synopsis_id)
    assert recompiled["pin_count"] == 1
    assert len(llm_inputs) == 2
    assert len(llm_inputs[1][1]) == 1
    assert llm_inputs[1][1][0]["id"] == str(pin_id)
    assert llm_inputs[1][1][0]["content"] == "Always keep customer data out of logs."
    assert llm_inputs[1][1][0]["created_at"]
    carried_pin = await async_session.get(MemoryNode, pin_id)
    assert carried_pin is not None
    assert carried_pin.parent_id == uuid.UUID(recompiled["synopsis_id"])
    assert carried_pin.metadata_ == {"user_declared": True}

    assert await mark_synopsis_stale(
        _OWNER,
        _TENANT,
        async_session,
        project_id=_PROJECT,
    ) is True
    stale_status = await get_persona_status(
        _OWNER,
        _TENANT,
        async_session,
        project_id=_PROJECT,
    )
    assert stale_status["is_stale"] is True
