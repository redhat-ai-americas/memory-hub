"""Cross-service integration: auth-issued API key to MCP write to PostgreSQL."""

from __future__ import annotations

import inspect
import os
import uuid
from typing import Any

import httpx
import pytest
from fastmcp import Client
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.memory import MemoryNode

pytestmark = pytest.mark.integration


def _tool_data(result: Any) -> dict[str, Any]:
    """Return structured tool data and give a useful failure for MCP errors."""
    assert not result.is_error, f"MCP tool returned an error: {result}"
    data = result.data if result.data is not None else result.structured_content
    if hasattr(data, "model_dump"):
        data = data.model_dump(mode="json")
    assert isinstance(data, dict), f"Expected structured MCP output, got {data!r}"
    return data


async def test_auth_issued_api_key_writes_memory_to_postgres(
    async_session: AsyncSession,
) -> None:
    """Use a real auth-issued API key through MCP and verify the persisted row."""
    auth_url = os.environ.get("MEMORYHUB_TEST_AUTH_URL", "http://127.0.0.1:8081")
    mcp_url = os.environ.get("MEMORYHUB_TEST_MCP_URL", "http://127.0.0.1:8080/mcp/")
    admin_key = os.environ.get("AUTH_ADMIN_KEY")
    assert admin_key, "The integration runner must provide a per-run AUTH_ADMIN_KEY."

    client_id = f"integration-auth-{uuid.uuid4().hex}"
    tenant_id = f"integration-tenant-{uuid.uuid4().hex}"
    content = f"Integration auth-to-memory persisted record {uuid.uuid4()}"

    try:
        async with httpx.AsyncClient(timeout=10) as auth_client:
            response = await auth_client.post(
                f"{auth_url.rstrip('/')}/admin/clients",
                headers={"X-Admin-Key": admin_key},
                json={
                    "client_id": client_id,
                    "client_name": "Integration auth-to-memory test client",
                    "identity_type": "user",
                    "tenant_id": tenant_id,
                    "default_scopes": ["memory:read:user", "memory:write:user"],
                },
            )
            assert response.status_code == 201, response.text
            api_key = response.json()["api_key"]
            assert api_key.startswith("mh-dev-")

        # API-key registration is stored against a stateful MCP connection.
        # FastMCP 4 defaults to stateless HTTP, so select its legacy handshake
        # when available. FastMCP 3 has no mode parameter and uses that handshake
        # by default.
        client_options = (
            {"mode": "legacy"}
            if "mode" in inspect.signature(Client).parameters
            else {}
        )
        async with Client(mcp_url, **client_options) as mcp_client:
            registration = _tool_data(
                await mcp_client.call_tool("register_session", {"api_key": api_key})
            )
            assert registration["user_id"] == client_id
            assert registration["scopes"] == ["memory:read:user", "memory:write:user"]

            write_result = _tool_data(
                await mcp_client.call_tool(
                    "write_memory",
                    {"content": content, "scope": "user", "extract_facts": "off"},
                )
            )

        memory_id = uuid.UUID(write_result["memory"]["id"])
        persisted = await async_session.scalar(
            select(MemoryNode).where(MemoryNode.id == memory_id)
        )
        assert persisted is not None
        assert persisted.content == content
        assert persisted.owner_id == client_id
        assert persisted.tenant_id == tenant_id
    finally:
        # The auth service has no client-delete endpoint. Remove only the
        # uniquely named client created by this test from its shared DB table.
        await async_session.rollback()
        await async_session.execute(
            text("DELETE FROM oauth_clients WHERE client_id = :client_id"),
            {"client_id": client_id},
        )
        await async_session.commit()
