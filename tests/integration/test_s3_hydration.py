"""End-to-end integration coverage for S3 spill and MCP read hydration."""

import importlib
import sys
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.schemas import MemoryNodeCreate, MemoryScope
from memoryhub_core.services.memory import create_memory as _svc_create_memory

pytestmark = pytest.mark.integration

_TENANT = "tenant_s3_hydration_integration"
_OWNER = "s3-hydration-integration-owner"


@pytest.mark.asyncio
async def test_mcp_read_hydrates_s3_spilled_memory(
    async_session: AsyncSession,
    embedding_service,
    minio_adapter,
    monkeypatch,
):
    monkeypatch.setenv("MEMORYHUB_S3_THRESHOLD_BYTES", "128")
    monkeypatch.setenv("MEMORYHUB_S3_PREFIX_CHARS", "48")
    full_content = "S3 integration round trip: " + "complete content remains available. " * 40

    node, _ = await _svc_create_memory(
        MemoryNodeCreate(
            content=full_content,
            scope=MemoryScope.USER,
            owner_id=_OWNER,
        ),
        async_session,
        embedding_service,
        tenant_id=_TENANT,
        skip_curation=True,
        s3_adapter=minio_adapter,
    )

    assert node.storage_type == "s3"
    assert node.content == full_content[:48]
    assert node.content_ref

    # Import lazily so ordinary unit-test collection does not require the MCP
    # server's optional runtime dependencies.
    mcp_root = Path(__file__).resolve().parents[2] / "memory-hub-mcp"
    mcp_root_string = str(mcp_root)
    if mcp_root_string not in sys.path:
        sys.path.insert(0, mcp_root_string)
    dispatcher = importlib.import_module("src.tools.memory")
    read_tool = importlib.import_module("src.tools.read_memory")

    async def get_test_session():
        return async_session, object()

    async def release_test_session(_generation):
        return None

    monkeypatch.setattr(
        read_tool,
        "get_claims_from_context",
        lambda: {
            "sub": _OWNER,
            "tenant_id": _TENANT,
            "scopes": ["memory:read:user"],
        },
    )
    monkeypatch.setattr(read_tool, "get_db_session", get_test_session)
    monkeypatch.setattr(read_tool, "release_db_session", release_test_session)
    monkeypatch.setattr(read_tool, "get_s3_adapter", lambda: minio_adapter)

    result = await dispatcher.memory(
        action="read",
        memory_id=str(node.id),
        options={"hydrate": True},
    )

    assert result["content"] == full_content
    assert result["hydrated"] is True
