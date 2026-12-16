"""PostgreSQL integration coverage for persisted conversation extraction."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.conversation import ConversationExtraction, ConversationThread
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.schemas import (
    ConversationMessageCreate,
    ConversationThreadCreate,
    MemoryScope,
    MessageRole,
)
from memoryhub_core.services import dreaming
from memoryhub_core.services.conversation import append_message, create_thread

pytestmark = pytest.mark.integration

_TENANT = "tenant_dreaming_integration"
_OWNER = "dreaming-integration-owner"


@pytest.mark.asyncio
async def test_extraction_persists_memory_provenance_and_advances_cursor(
    async_session: AsyncSession,
    embedding_service,
    monkeypatch,
):
    thread = await create_thread(
        async_session,
        tenant_id=_TENANT,
        data=ConversationThreadCreate(scope=MemoryScope.USER, title="integration extraction"),
        owner_id=_OWNER,
    )
    await append_message(
        async_session,
        tenant_id=_TENANT,
        thread_id=thread.id,
        data=ConversationMessageCreate(
            thread_id=thread.id,
            role=MessageRole.USER,
            actor_id=_OWNER,
            content="We deploy the catalog service every Friday.",
        ),
    )
    await append_message(
        async_session,
        tenant_id=_TENANT,
        thread_id=thread.id,
        data=ConversationMessageCreate(
            thread_id=thread.id,
            role=MessageRole.ASSISTANT,
            actor_id="assistant",
            content="I will remember the weekly release schedule.",
        ),
    )

    async def fake_extraction(_formatted_messages, _system_prompt, **_kwargs):
        return [
            {
                "content": "The catalog service is deployed every Friday.",
                "weight": 0.8,
                "content_type": "experiential",
                "domains": ["catalog service"],
            }
        ]

    monkeypatch.setattr(dreaming, "_call_extraction_llm", fake_extraction)

    result = await dreaming.extract_from_thread(
        async_session,
        thread_id=thread.id,
        tenant_id=_TENANT,
        owner_id=_OWNER,
        embedding_service=embedding_service,
        model_override="integration-test-extractor",
        url_override="http://unused.invalid",
    )

    persisted_thread = await async_session.get(ConversationThread, thread.id)
    memories = (
        await async_session.execute(
            select(MemoryNode).where(
                MemoryNode.owner_id == _OWNER,
                MemoryNode.tenant_id == _TENANT,
            )
        )
    ).scalars().all()
    extractions = (
        await async_session.execute(
            select(ConversationExtraction).where(ConversationExtraction.thread_id == thread.id)
        )
    ).scalars().all()

    assert result["extracted_count"] == 1
    assert result["cursor"] == 2
    assert result["failures"] == 0
    assert persisted_thread.extraction_cursor == 2
    assert len(memories) == 1
    assert memories[0].content == "The catalog service is deployed every Friday."
    assert len(extractions) == 1
    assert extractions[0].memory_node_id == memories[0].id
    assert extractions[0].source_messages == [1, 2]
    assert extractions[0].extraction_model == "integration-test-extractor"
