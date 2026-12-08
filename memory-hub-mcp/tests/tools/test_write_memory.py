"""Tests for write_memory tool."""

import inspect

import pytest
import src.tools.auth as auth_mod
from fastmcp.exceptions import ToolError
from src.tools.write_memory import write_memory


def test_write_memory_is_decorated():
    """Verify write_memory is a decorated MCP tool."""
    assert hasattr(write_memory, "__fastmcp__"), (
        "write_memory should be decorated with @mcp.tool"
    )


def test_write_memory_is_async():
    """The tool function must be async."""
    assert inspect.iscoroutinefunction(write_memory)


def test_write_memory_has_required_parameters():
    """Verify the function signature includes all expected parameters."""
    sig = inspect.signature(write_memory)
    param_names = set(sig.parameters.keys())

    required = {"content", "scope", "owner_id"}
    assert required.issubset(param_names), (
        f"Missing required params: {required - param_names}"
    )

    optional = {"weight", "parent_id", "branch_type", "metadata", "ctx", "force"}
    assert optional.issubset(param_names), (
        f"Missing optional params: {optional - param_names}"
    )


def test_write_memory_default_values():
    """Verify default values for optional parameters."""
    sig = inspect.signature(write_memory)
    params = sig.parameters

    # None: the default weight of the person the agent acts for (Preferences & privacy).
    assert params["weight"].default is None
    assert params["parent_id"].default is None
    assert params["branch_type"].default is None
    assert params["metadata"].default is None
    assert params["force"].default is False


@pytest.mark.asyncio
async def test_write_memory_rejects_orphan_branch():
    """Regression for #48: branch_type without parent_id is invalid.

    A branch must attach to a parent memory. The previous validation only
    rejected the inverse (parent_id without branch_type), accepting orphans
    silently and producing memory nodes that claimed to be branches but had
    no parent.
    """
    auth_mod._current_session = {
        "user_id": "wjackson",
        "scopes": ["user"],
        "identity_type": "user",
    }
    try:
        with pytest.raises(ToolError) as exc_info:
            await write_memory(
                content="orphan branch attempt",
                scope="user",
                branch_type="rationale",
            )
    finally:
        auth_mod._current_session = None

    assert "parent_id is required" in str(exc_info.value), str(exc_info.value)
    assert "branch_type" in str(exc_info.value), str(exc_info.value)


@pytest.mark.asyncio
async def test_write_memory_still_rejects_parent_without_branch_type():
    """The inverse guard must still fire: parent_id without branch_type is invalid."""
    import uuid as _uuid

    auth_mod._current_session = {
        "user_id": "wjackson",
        "scopes": ["user"],
        "identity_type": "user",
    }
    try:
        with pytest.raises(ToolError) as exc_info:
            await write_memory(
                content="branch with no type",
                scope="user",
                parent_id=str(_uuid.uuid4()),
            )
    finally:
        auth_mod._current_session = None

    assert "branch_type is required" in str(exc_info.value), str(exc_info.value)


@pytest.mark.asyncio
async def test_write_memory_forwards_tenant_id_to_service():
    """Phase 3 (#46): the tool must forward the caller's tenant_id from
    claims into create_memory so the persisted row carries the correct
    tenant rather than falling through to the column server_default."""
    import datetime as _dt
    import uuid as _uuid
    from unittest.mock import AsyncMock, MagicMock, patch

    from memoryhub_core.models.schemas import MemoryNodeRead, MemoryScope, StorageType

    fake_node = MemoryNodeRead(
        id=_uuid.uuid4(),
        parent_id=None,
        content="hello",
        stub="hello",
        storage_type=StorageType.INLINE,
        content_ref=None,
        weight=0.7,
        scope=MemoryScope.USER,
        branch_type=None,
        owner_id="wjackson",
        tenant_id="tenant_a",
        is_current=True,
        version=1,
        previous_version_id=None,
        metadata=None,
        created_at=_dt.datetime.now(_dt.UTC),
        updated_at=_dt.datetime.now(_dt.UTC),
        expires_at=None,
        has_children=False,
        has_rationale=False,
        branch_count=0,
        content_type="experiential",
    )
    fake_curation = {
        "blocked": False,
        "reason": None,
        "detail": None,
        "similar_count": 0,
        "nearest_id": None,
        "nearest_score": None,
        "flags": [],
    }

    mock_session = MagicMock()
    mock_gen = AsyncMock()
    fake_claims = {
        "sub": "wjackson",
        "identity_type": "user",
        "tenant_id": "tenant_a",
        "scopes": ["memory:write:user", "memory:read:user"],
    }

    with (
        patch(
            "src.tools.write_memory.get_claims_from_context",
            return_value=fake_claims,
        ),
        patch(
            "src.tools.write_memory.get_db_session",
            return_value=(mock_session, mock_gen),
        ),
        patch(
            "src.tools.write_memory.release_db_session",
            new_callable=AsyncMock,
        ),
        patch(
            "src.tools.write_memory.get_embedding_service",
            return_value=MagicMock(max_tokens=8192),
        ),
        patch(
            "src.tools.write_memory.create_memory",
            new_callable=AsyncMock,
            return_value=(fake_node, fake_curation),
        ) as mock_create_memory,
        patch(
            "src.tools.write_memory.broadcast_after_write",
            new_callable=AsyncMock,
        ),
    ):
        result = await write_memory(
            content="hello",
            scope="user",
            owner_id="wjackson",
            content_type="experiential",
        )

    assert "error" not in result or result.get("error") is not True
    assert result["memory"]["content_type"] == "experiential"
    _, kwargs = mock_create_memory.call_args
    assert kwargs.get("tenant_id") == "tenant_a", (
        f"Expected tenant_id='tenant_a' forwarded from claims into create_memory, "
        f"got kwargs={kwargs}"
    )


@pytest.mark.asyncio
async def test_write_memory_gated_returns_structured_response():
    """Near-duplicate gate returns structured response, not ToolError."""
    import uuid as _uuid
    from unittest.mock import AsyncMock, MagicMock, patch

    fake_curation = {
        "blocked": True,
        "gated": True,
        "reason": "near_duplicate",
        "detail": "Memory is 92% similar to existing memory abc",
        "similar_count": 1,
        "nearest_id": _uuid.uuid4(),
        "nearest_score": 0.92,
        "existing_memory_id": "abc-123",
        "existing_memory_stub": "Existing memory text.",
        "recommendation": "update_existing",
        "flags": [],
    }
    fake_claims = {
        "sub": "wjackson",
        "identity_type": "user",
        "tenant_id": "default",
        "scopes": ["memory:write:user", "memory:read:user"],
    }

    with (
        patch(
            "src.tools.write_memory.get_claims_from_context", return_value=fake_claims
        ),
        patch(
            "src.tools.write_memory.get_db_session",
            return_value=(MagicMock(), AsyncMock()),
        ),
        patch("src.tools.write_memory.release_db_session", new_callable=AsyncMock),
        patch("src.tools.write_memory.get_embedding_service", return_value=MagicMock(max_tokens=8192)),
        patch(
            "src.tools.write_memory.create_memory",
            new_callable=AsyncMock,
            return_value=(None, fake_curation),
        ),
        patch(
            "src.tools.write_memory._get_cache_impact",
            new_callable=AsyncMock,
            return_value={"compiled_count": 28, "will_recompile": True},
        ),
    ):
        result = await write_memory(content="near-dup content", scope="user", content_type="experiential")

    assert result["memory"] is None
    assert result["curation"]["gated"] is True
    assert result["curation"]["reason"] == "near_duplicate"
    assert result["curation"]["existing_memory_id"] == "abc-123"
    assert result["curation"]["existing_memory_stub"] == "Existing memory text."
    assert result["curation"]["cache_impact"]["compiled_count"] == 28


@pytest.mark.asyncio
async def test_write_memory_regex_block_still_raises_tool_error():
    """Hard blocks (regex: secrets) still raise ToolError, not structured response."""
    from unittest.mock import AsyncMock, MagicMock, patch

    fake_curation = {
        "blocked": True,
        "reason": "secrets_scan",
        "detail": "AWS access key detected",
        "similar_count": 0,
        "nearest_id": None,
        "nearest_score": None,
        "flags": [],
    }
    fake_claims = {
        "sub": "wjackson",
        "identity_type": "user",
        "tenant_id": "default",
        "scopes": ["memory:write:user", "memory:read:user"],
    }

    with (
        patch(
            "src.tools.write_memory.get_claims_from_context", return_value=fake_claims
        ),
        patch(
            "src.tools.write_memory.get_db_session",
            return_value=(MagicMock(), AsyncMock()),
        ),
        patch("src.tools.write_memory.release_db_session", new_callable=AsyncMock),
        patch("src.tools.write_memory.get_embedding_service", return_value=MagicMock(max_tokens=8192)),
        patch(
            "src.tools.write_memory.create_memory",
            new_callable=AsyncMock,
            return_value=(None, fake_curation),
        ),
        pytest.raises(ToolError, match="Curation rule blocked write: secrets_scan"),
    ):
        await write_memory(content="AKIAIOSFODNN7EXAMPLE", scope="user", content_type="experiential")


@pytest.mark.asyncio
async def test_write_memory_force_forwarded_to_create_memory():
    """force=True is forwarded to create_memory."""
    import datetime as _dt
    import uuid as _uuid
    from unittest.mock import AsyncMock, MagicMock, patch

    from memoryhub_core.models.schemas import MemoryNodeRead, MemoryScope, StorageType

    fake_node = MemoryNodeRead(
        id=_uuid.uuid4(),
        parent_id=None,
        content="forced write",
        stub="forced write",
        storage_type=StorageType.INLINE,
        content_ref=None,
        weight=0.7,
        scope=MemoryScope.USER,
        branch_type=None,
        owner_id="wjackson",
        tenant_id="default",
        is_current=True,
        version=1,
        previous_version_id=None,
        metadata=None,
        created_at=_dt.datetime.now(_dt.UTC),
        updated_at=_dt.datetime.now(_dt.UTC),
        expires_at=None,
        has_children=False,
        has_rationale=False,
        branch_count=0,
        content_type="experiential",
    )
    fake_curation = {
        "blocked": False,
        "reason": None,
        "detail": None,
        "similar_count": 1,
        "nearest_id": _uuid.uuid4(),
        "nearest_score": 0.92,
        "flags": ["possible_duplicate"],
    }
    fake_claims = {
        "sub": "wjackson",
        "identity_type": "user",
        "tenant_id": "default",
        "scopes": ["memory:write:user", "memory:read:user"],
    }

    with (
        patch(
            "src.tools.write_memory.get_claims_from_context", return_value=fake_claims
        ),
        patch(
            "src.tools.write_memory.get_db_session",
            return_value=(MagicMock(), AsyncMock()),
        ),
        patch("src.tools.write_memory.release_db_session", new_callable=AsyncMock),
        patch("src.tools.write_memory.get_embedding_service", return_value=MagicMock(max_tokens=8192)),
        patch(
            "src.tools.write_memory.create_memory",
            new_callable=AsyncMock,
            return_value=(fake_node, fake_curation),
        ) as mock_create,
        patch("src.tools.write_memory.broadcast_after_write", new_callable=AsyncMock),
    ):
        result = await write_memory(content="forced write", scope="user", force=True, content_type="experiential")

    assert result["memory"] is not None
    assert result["memory"]["content_type"] == "experiential"
    _, kwargs = mock_create.call_args
    assert kwargs.get("force") is True


@pytest.mark.asyncio
async def test_write_memory_response_includes_procedural_content_type():
    """#552: write echoes stored content_type so callers can confirm vs the default."""
    import datetime as _dt
    import uuid as _uuid
    from unittest.mock import AsyncMock, MagicMock, patch

    from memoryhub_core.models.schemas import MemoryNodeRead, MemoryScope, StorageType

    fake_node = MemoryNodeRead(
        id=_uuid.uuid4(),
        parent_id=None,
        content="Deploy to staging",
        stub="Deploy to staging",
        storage_type=StorageType.INLINE,
        content_ref=None,
        weight=0.9,
        scope=MemoryScope.USER,
        branch_type=None,
        owner_id="wjackson",
        tenant_id="default",
        is_current=True,
        version=1,
        previous_version_id=None,
        metadata=None,
        created_at=_dt.datetime.now(_dt.UTC),
        updated_at=_dt.datetime.now(_dt.UTC),
        expires_at=None,
        has_children=False,
        has_rationale=False,
        branch_count=0,
        content_type="procedural",
    )
    fake_curation = {
        "blocked": False,
        "reason": None,
        "detail": None,
        "similar_count": 0,
        "nearest_id": None,
        "nearest_score": None,
        "flags": [],
    }
    fake_claims = {
        "sub": "wjackson",
        "identity_type": "user",
        "tenant_id": "default",
        "scopes": ["memory:write:user", "memory:read:user"],
    }

    with (
        patch("src.tools.write_memory.get_claims_from_context", return_value=fake_claims),
        patch(
            "src.tools.write_memory.get_db_session",
            return_value=(MagicMock(), AsyncMock()),
        ),
        patch("src.tools.write_memory.release_db_session", new_callable=AsyncMock),
        patch(
            "src.tools.write_memory.get_embedding_service",
            return_value=MagicMock(max_tokens=8192),
        ),
        patch(
            "src.tools.write_memory.create_memory",
            new_callable=AsyncMock,
            return_value=(fake_node, fake_curation),
        ),
        patch("src.tools.write_memory.broadcast_after_write", new_callable=AsyncMock),
    ):
        result = await write_memory(
            content="Deploy to staging",
            scope="user",
            content_type="procedural",
        )

    assert result["memory"]["content_type"] == "procedural"


def _prefs(weight=0.7, topics=(), exclude=("credentials",), scope="user"):
    from memoryhub_core.services.user_prefs import BUILTIN_TENANT, defaults_for

    prefs = defaults_for(BUILTIN_TENANT)
    prefs["write"]["default_weight"] = weight
    prefs["write"]["default_scope"] = scope
    prefs["behavior"]["custom_exclude"] = list(topics)
    prefs["behavior"]["exclude"] = list(exclude)
    return prefs


async def _write_as_agent(prefs, *, scope="user", **kwargs):
    """Call write_memory as alice's agent with her preferences; returns (result or error, create mock, audit mock)."""
    import datetime as _dt
    import uuid as _uuid
    from unittest.mock import AsyncMock, MagicMock, patch

    from memoryhub_core.models.schemas import MemoryNodeRead, MemoryScope, StorageType

    node = MemoryNodeRead(
        id=_uuid.uuid4(), parent_id=None, content="x", stub="x", storage_type=StorageType.INLINE,
        content_ref=None, weight=0.5, scope=MemoryScope.USER, branch_type=None, owner_id="alice-agent",
        tenant_id="tenant_a", is_current=True, version=1, previous_version_id=None, metadata=None,
        created_at=_dt.datetime.now(_dt.UTC), updated_at=_dt.datetime.now(_dt.UTC), expires_at=None,
        has_children=False, has_rationale=False, branch_count=0, content_type="experiential",
    )
    curation = {"blocked": False, "reason": None, "detail": None, "similar_count": 0, "nearest_id": None,
                "nearest_score": None, "flags": []}
    claims = {"sub": "alice-agent", "identity_type": "service", "tenant_id": "tenant_a",
              "scopes": ["memory:write:user", "memory:read:user"]}
    with (
        patch("src.tools.write_memory.get_claims_from_context", return_value=claims),
        patch("src.tools.write_memory.get_db_session", return_value=(MagicMock(), AsyncMock())),
        patch("src.tools.write_memory.release_db_session", new_callable=AsyncMock),
        patch("src.tools.write_memory.get_embedding_service", return_value=MagicMock(max_tokens=8192)),
        patch("src.tools.write_memory._person_prefs", new_callable=AsyncMock, return_value=("alice", prefs)),
        patch("src.tools.write_memory.create_memory", new_callable=AsyncMock,
              return_value=(node, curation)) as create,
        patch("src.tools.write_memory.record_audit_event", new_callable=AsyncMock) as audit,
        patch("src.tools.write_memory.broadcast_after_write", new_callable=AsyncMock),
    ):
        try:
            result = await write_memory(scope=scope, owner_id="alice-agent", content_type="experiential",
                                        **kwargs)
        except ToolError as exc:
            result = exc
    return result, create, audit


@pytest.mark.asyncio
async def test_omitted_weight_is_the_persons_default_and_an_explicit_one_wins():
    _, create, _ = await _write_as_agent(_prefs(weight=0.4), content="Prefers metric units")
    assert create.call_args.args[0].weight == 0.4
    _, create, _ = await _write_as_agent(_prefs(weight=0.4), content="Prefers metric units", weight=0.9)
    assert create.call_args.args[0].weight == 0.9


@pytest.mark.asyncio
async def test_omitted_scope_uses_the_persons_default_and_an_explicit_one_wins():
    from unittest.mock import patch

    from memoryhub_core.models.schemas import MemoryScope

    with (patch("src.tools.write_memory.PROJECT_ISOLATION_ENABLED", False),
          patch("src.tools.write_memory.authorize_write", return_value=True)):
        _, create, _ = await _write_as_agent(_prefs(scope="project"), scope=None,
                                             content="Project decision", project_id="atlas-p")
        assert create.call_args.args[0].scope == MemoryScope.PROJECT
        _, create, _ = await _write_as_agent(_prefs(scope="project"), scope="user",
                                             content="Private note")
        assert create.call_args.args[0].scope == MemoryScope.USER


@pytest.mark.asyncio
@pytest.mark.parametrize("content, prefs, reason", [
    ("Alice's SALARY review is in March", _prefs(topics=["salary"]), "salary"),
    ("Call me at 555-123-4567", _prefs(exclude=["personal_data"]), "personal data"),
])
async def test_never_store_refuses_the_write_and_audits_a_denial(content, prefs, reason):
    result, create, audit = await _write_as_agent(prefs, content=content)
    assert isinstance(result, ToolError) and "Preferences & privacy" in str(result)
    assert "alice" not in str(result) and reason not in str(result)
    create.assert_not_called()
    denied = [c.kwargs for c in audit.call_args_list if c.kwargs["decision"] == "denied"]
    assert denied and denied[0]["metadata"] == {"blocked_by": "user_preferences", "rule": "never_store"}
    assert not [c for c in audit.call_args_list if c.kwargs["decision"] == "allowed"]


@pytest.mark.asyncio
async def test_credentials_stay_with_the_secrets_curation_rule():
    """The profile's "credentials" choice does not pre-empt curation's own block and message."""
    _, create, _ = await _write_as_agent(_prefs(exclude=["credentials"]), content="token = 'abcdefgh12345678'")
    create.assert_called_once()


@pytest.mark.asyncio
async def test_a_topic_matches_whole_words_only():
    _, create, _ = await _write_as_agent(_prefs(topics=["art"]), content="The start of the cart")
    create.assert_called_once()
