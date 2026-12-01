"""Basic route tests for the MemoryHub UI BFF API.

Uses httpx's AsyncClient with the ASGI transport so no real database or
embedding service is needed. Database sessions are overridden with a mock
that returns empty/predictable results.
"""

import uuid
from datetime import UTC, datetime
from unittest.mock import ANY, AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from src.authorization import Access, Principal, get_access
from src.config import Settings, get_settings
from src.database import get_db
from src.main import app

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_node(**kwargs) -> MagicMock:
    """Build a minimal MemoryNode-like mock."""
    node_id = kwargs.get("id", uuid.uuid4())
    defaults = {
        "id": node_id,
        "content": "Test memory content",
        "stub": "Test stub",
        "scope": "project",
        "scope_id": "demo-project",
        "status": "active",
        "tenant_id": "default",
        "weight": 0.8,
        "branch_type": None,
        "owner_id": "test-user",
        "version": 1,
        "is_current": True,
        "parent_id": None,
        "previous_version_id": None,
        "metadata_": None,
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "updated_at": datetime(2026, 1, 2, tzinfo=UTC),
        "expires_at": None,
    }
    defaults.update(kwargs)
    m = MagicMock()
    for k, v in defaults.items():
        setattr(m, k, v)
    return m


def _scalar_result(value):
    """Mock that returns value from scalar_one() or scalar_one_or_none()."""
    r = MagicMock()
    r.scalar_one.return_value = value
    r.scalar_one_or_none.return_value = value
    r.scalars.return_value.all.return_value = []
    r.fetchall.return_value = []
    return r


def _review_result(report, memory=None):
    r = MagicMock()
    r.one_or_none.return_value = (report, memory) if report is not None else None
    r.scalar_one_or_none.return_value = report
    return r


def _scalars_result(items):
    """Mock that returns items from scalars().all()."""
    r = MagicMock()
    r.scalars.return_value.all.return_value = items
    r.scalar_one.return_value = len(items)
    r.fetchall.return_value = []
    return r


def _fetchall_result(rows):
    """Mock that returns rows from fetchall() — used for raw SQL / CTE results."""
    r = MagicMock()
    r.fetchall.return_value = rows
    r.scalar_one_or_none.return_value = None
    return r


def _make_db_session(execute_side_effects: list):
    """Build an async DB session mock with a queue of execute() return values.

    Each execute() call also records the statement passed in, so tests that
    care about the compiled SQL can inspect the full list in
    ``session.executed_statements`` after the route runs. See
    ``_statement_mentions_tenant_filter`` for the #46 Phase 6 cross-tenant
    test helper.
    """
    session = AsyncMock()
    session.executed_statements = []

    results = list(execute_side_effects)

    async def _execute(stmt, *args, **kwargs):
        session.executed_statements.append(stmt)
        if not results:
            raise AssertionError(
                "execute() called more times than _make_db_session was "
                f"given results for (statement={stmt!r})"
            )
        return results.pop(0)

    session.execute = _execute
    return session


def _statement_mentions_tenant_filter(stmt, tenant_id: str) -> bool:
    """Return True if the compiled SQL for ``stmt`` references the tenant.

    Works for both SQLAlchemy Core/ORM Select/Update statements (which we
    compile with ``literal_binds=True`` so the tenant string shows up
    inline) and for ``sqlalchemy.text()`` statements (whose ``text`` attr
    is a raw string and whose parameters we can't reach here; those are
    checked by call-site assertions on the execute() args instead).

    The BFF's tenant predicate is always a column equality on
    ``tenant_id``, so checking that the compiled SQL contains both the
    string ``tenant_id`` and the tenant value is a sound -- if slightly
    crude -- way of proving the filter is wired up.
    """
    try:
        compiled = stmt.compile(compile_kwargs={"literal_binds": True})
    except Exception:
        return False
    sql = str(compiled)
    return "tenant_id" in sql and f"'{tenant_id}'" in sql


def _make_settings(tenant_id: str = "default") -> Settings:
    """Build a Settings instance with a specific tenant_id for tests.

    Explicitly passing every required field avoids picking up whatever
    MEMORYHUB_* env vars happen to be set in the test runner's shell, so
    tests are reproducible across dev machines.
    """
    return Settings(
        db_host="localhost",
        db_port=5432,
        db_name="memoryhub",
        db_user="memoryhub",
        db_password="",
        embedding_url="",
        mcp_server_url="http://mcp-server:8080/mcp/",
        ui_tenant_id=tenant_id,
        admin_key="test-technical-key",
    )


@pytest.fixture
def test_settings():
    return _make_settings(tenant_id="default")


@pytest.fixture(autouse=True)
def authenticated_admin():
    """Legacy route contracts run as an authenticated Admin on shared data."""
    def override_access():
        settings = app.dependency_overrides.get(get_settings, get_settings)()
        return Access(
            principal=Principal("test-user", "admin", settings.ui_tenant_id),
            agents={"test-client"},
            projects={"demo-project"},
            project_admins={"demo-project"},
            human_projects={"demo-project"},
            human_project_admins={"demo-project"},
            moderation_scopes={"project", "campaign", "role", "organizational"},
        )

    app.dependency_overrides[get_access] = override_access
    yield
    app.dependency_overrides.pop(get_access, None)


# ---------------------------------------------------------------------------
# Sync TestClient tests (simpler for basic checks)
# ---------------------------------------------------------------------------


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=True)


class TestHealthz:
    def test_healthz_returns_200(self, client):
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


class TestPublicConfig:
    def test_returns_default_placeholders_when_env_unset(self, client, test_settings):
        app.dependency_overrides[get_settings] = lambda: test_settings
        try:
            response = client.get("/api/public-config")
            assert response.status_code == 200
            body = response.json()
            # Defaults from config.py Settings — obviously-wrong placeholders
            # so the UI doesn't silently render a localhost URL.
            assert body["mcp_url"] == "https://mcp-server.example.com/mcp/"
            assert body["auth_url"] == "https://auth-server.example.com"
        finally:
            app.dependency_overrides.pop(get_settings, None)

    def test_returns_configured_public_urls(self, client):
        custom_settings = Settings(
            db_host="localhost",
            db_port=5432,
            db_name="memoryhub",
            db_user="memoryhub",
            db_password="",
            embedding_url="",
            mcp_server_url="http://mcp-server:8080/mcp/",
            public_mcp_url="https://mcp.cluster-xyz.example.com/mcp/",
            public_auth_url="https://auth.cluster-xyz.example.com",
        )
        app.dependency_overrides[get_settings] = lambda: custom_settings
        try:
            response = client.get("/api/public-config")
            assert response.status_code == 200
            body = response.json()
            assert body["mcp_url"] == "https://mcp.cluster-xyz.example.com/mcp/"
            assert body["auth_url"] == "https://auth.cluster-xyz.example.com"
        finally:
            app.dependency_overrides.pop(get_settings, None)


# ---------------------------------------------------------------------------
# Async client tests using mocked DB
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGraphEndpoint:
    async def test_returns_graph_structure(self, test_settings):
        node = _make_node()

        # execute() is called twice: once for nodes, once for relationships
        db_session = _make_db_session(
            [
                _scalars_result([node]),  # MemoryNode query
                _scalars_result([]),  # MemoryRelationship query
            ]
        )

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/graph")

            assert response.status_code == 200
            body = response.json()
            assert "nodes" in body
            assert "edges" in body
            assert isinstance(body["nodes"], list)
            assert isinstance(body["edges"], list)
            assert len(body["nodes"]) == 1
            assert body["nodes"][0]["id"] == str(node.id)
        finally:
            app.dependency_overrides.clear()

    async def test_empty_graph_returns_empty_lists(self, test_settings):
        db_session = _make_db_session(
            [
                _scalars_result([]),  # no nodes
            ]
        )

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/graph")

            assert response.status_code == 200
            body = response.json()
            assert body["nodes"] == []
            assert body["edges"] == []
        finally:
            app.dependency_overrides.clear()


@pytest.mark.asyncio
class TestStatsEndpoint:
    async def test_returns_stats_structure(self, test_settings):
        node = _make_node()

        # total count, scope breakdown, recent nodes
        total_result = _scalar_result(5)
        scope_result = MagicMock()
        scope_result.fetchall.return_value = [("user", 3), ("project", 2)]
        recent_result = _scalars_result([node])

        db_session = _make_db_session([total_result, scope_result, recent_result])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        # Patch the MCP health check so we don't make a real HTTP call
        with patch("src.routes.httpx.AsyncClient") as mock_client_cls:
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_http = AsyncMock()
            mock_http.__aenter__ = AsyncMock(return_value=mock_http)
            mock_http.__aexit__ = AsyncMock(return_value=None)
            mock_http.get = AsyncMock(return_value=mock_resp)
            mock_client_cls.return_value = mock_http

            try:
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                    response = await ac.get("/api/stats")

                assert response.status_code == 200
                body = response.json()
                assert "total_memories" in body
                assert "scope_counts" in body
                assert "recent_activity" in body
                assert "mcp_health" in body
                assert body["total_memories"] == 5
                assert len(body["scope_counts"]) == 2
            finally:
                app.dependency_overrides.clear()


@pytest.mark.asyncio
class TestMemoryDetailEndpoint:
    async def test_returns_404_for_nonexistent_id(self, test_settings):
        missing_id = str(uuid.uuid4())

        # node lookup returns None, no further queries needed
        db_session = _make_db_session([_scalar_result(None)])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get(f"/api/memory/{missing_id}")

            assert response.status_code == 404
            assert "not found" in response.json()["detail"].lower()
        finally:
            app.dependency_overrides.clear()

    async def test_returns_detail_for_existing_node(self, test_settings):
        node = _make_node()

        node_result = _scalar_result(node)
        count_result = _scalar_result(0)  # no children
        rel_result = _scalars_result([])  # no relationships

        db_session = _make_db_session([node_result, count_result, rel_result])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get(f"/api/memory/{node.id}")

            assert response.status_code == 200
            body = response.json()
            assert body["id"] == str(node.id)
            assert body["children_count"] == 0
            assert body["relationships"] == []
        finally:
            app.dependency_overrides.clear()

    async def test_returns_422_for_invalid_uuid(self, test_settings):
        # DB is never reached (UUID parse fails first), but we still override it
        # to avoid SQLAlchemy trying to create a real connection during teardown.
        db_session = _make_db_session([])
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/memory/not-a-uuid")

            assert response.status_code == 422
        finally:
            app.dependency_overrides.clear()


@pytest.mark.asyncio
class TestMemoryHistoryEndpoint:
    """Regression tests for the /api/memory/{id}/history walker fix (#63).

    The BFF endpoint previously hand-rolled a backward-only walker that was
    a parallel copy of the bug fixed by #49 at the service layer. The fix
    delegates to ``memoryhub.services.memory.get_memory_history`` so that
    middle-version IDs resolve the full chain. These tests pin the route's
    contract with the service function so a future refactor can't silently
    reintroduce the backward-only walk.
    """

    async def test_returns_full_chain_from_service(self, test_settings):
        memory_id = uuid.uuid4()
        v1_id = uuid.uuid4()
        v2_id = uuid.uuid4()
        v3_id = memory_id  # caller passed the current version

        # Service returns a dict with newest-first "versions" list; this
        # mirrors the real get_memory_history shape so the test catches
        # mock/real drift the way #52 taught us to.
        v1 = MagicMock(
            id=v1_id,
            version=1,
            is_current=False,
            stub="v1 stub",
            content="v1 content",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
            tenant_id="default",
            scope="project",
            deleted_at=None,
        )
        v2 = MagicMock(
            id=v2_id,
            version=2,
            is_current=False,
            stub="v2 stub",
            content="v2 content",
            created_at=datetime(2026, 1, 2, tzinfo=UTC),
            tenant_id="default",
            scope="project",
            deleted_at=None,
        )
        v3 = MagicMock(
            id=v3_id,
            version=3,
            is_current=True,
            stub="v3 stub",
            content="v3 content",
            created_at=datetime(2026, 1, 3, tzinfo=UTC),
            tenant_id="default",
            scope="project",
            deleted_at=None,
        )
        service_result = {
            "versions": [v3, v2, v1],  # newest-first
            "total_versions": 3,
            "has_more": False,
            "offset": 0,
        }

        db_session = _make_db_session([
            _scalar_result(_make_node(id=memory_id)), _scalars_result([v1, v2, v3]),
        ])
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        with patch(
            "memoryhub_core.services.memory_views.get_memory_history",
            new=AsyncMock(return_value=service_result),
        ) as mock_service:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.get(f"/api/memory/{memory_id}/history")

                assert response.status_code == 200
                body = response.json()
                assert len(body) == 3
                # Newest first — the whole point of the #63 fix is that the
                # BFF now gets a sorted chain regardless of which version ID
                # the caller passed, not a truncated backward walk.
                assert [v["version"] for v in body] == [3, 2, 1]
                assert body[0]["id"] == str(v3_id)
                assert body[0]["is_current"] is True
                assert body[2]["id"] == str(v1_id)
                assert body[2]["is_current"] is False

                # Verify the BFF delegates to the service function (not a
                # hand-rolled walker) and passes a large max_versions to
                # preserve the unpaginated BFF contract.
                mock_service.assert_awaited_once()
                call_kwargs = mock_service.await_args.kwargs
                assert call_kwargs["memory_id"] == memory_id
                assert call_kwargs["max_versions"] >= 1000
            finally:
                app.dependency_overrides.clear()

    async def test_returns_404_when_service_raises_not_found(self, test_settings):
        from memoryhub_core.services.exceptions import MemoryNotFoundError

        missing_id = uuid.uuid4()

        db_session = _make_db_session([_scalar_result(_make_node(id=missing_id))])
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        with patch(
            "memoryhub_core.services.memory_views.get_memory_history",
            new=AsyncMock(side_effect=MemoryNotFoundError(missing_id)),
        ):
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.get(f"/api/memory/{missing_id}/history")

                assert response.status_code == 404
                assert "not found" in response.json()["detail"].lower()
            finally:
                app.dependency_overrides.clear()

    async def test_returns_422_for_invalid_uuid(self, test_settings):
        db_session = _make_db_session([])
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as ac:
                response = await ac.get("/api/memory/not-a-uuid/history")

            assert response.status_code == 422
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Helpers for the new test classes
# ---------------------------------------------------------------------------


def _mock_httpx_response(status_code: int = 200, json_body=None, text_body: str = ""):
    """Build a MagicMock that quacks like an httpx.Response."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.json = MagicMock(return_value=json_body if json_body is not None else {})
    resp.text = text_body
    return resp


def _patch_admin_httpx(response):
    """Patch ``src.routes.httpx.AsyncClient`` to return ``response`` for any request.

    Mirrors the pattern in ``TestStatsEndpoint`` so the BFF's outbound calls
    to the auth service stay in-process during tests.
    """
    mock_http = AsyncMock()
    mock_http.__aenter__ = AsyncMock(return_value=mock_http)
    mock_http.__aexit__ = AsyncMock(return_value=None)
    mock_http.request = AsyncMock(return_value=response)
    mock_http.get = AsyncMock(return_value=response)
    mock_http.post = AsyncMock(return_value=response)
    mock_http.patch = AsyncMock(return_value=response)
    return patch("src.routes.httpx.AsyncClient", return_value=mock_http), mock_http


def _make_rule(**kwargs) -> MagicMock:
    """Build a CuratorRule-like mock."""
    rule_id = kwargs.get("id", uuid.uuid4())
    defaults = {
        "id": rule_id,
        "name": "Test rule",
        "description": "A rule for tests",
        "trigger": "on_write",
        "tier": "regex",
        "config": {"pattern": "foo"},
        "action": "block",
        "scope_filter": None,
        "layer": "user",
        "owner_id": "test-user",
        "tenant_id": "default",
        "override": False,
        "enabled": True,
        "priority": 100,
        "version": 1,
        "is_current": True,
        "previous_version_id": None,
        "edited_by": None,
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "updated_at": datetime(2026, 1, 2, tzinfo=UTC),
    }
    defaults.update(kwargs)
    m = MagicMock()
    for k, v in defaults.items():
        setattr(m, k, v)
    return m


def _make_contradiction(**kwargs) -> MagicMock:
    """Build a ContradictionReport-like mock."""
    report_id = kwargs.get("id", uuid.uuid4())
    defaults = {
        "id": report_id,
        "memory_id": uuid.uuid4(),
        "observed_behavior": "User did the opposite",
        "confidence": 0.9,
        "reporter": "test-agent",
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "resolved": False,
        "resolved_at": None,
    }
    defaults.update(kwargs)
    m = MagicMock()
    for k, v in defaults.items():
        setattr(m, k, v)
    return m


# ---------------------------------------------------------------------------
# /api/graph/search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGraphSearchEndpoint:
    async def test_text_fallback_returns_matches(self, test_settings):
        # embedding_url is empty in the fixture, so the route takes the text
        # fallback branch and runs a single ORM query.
        node = _make_node()
        db_session = _make_db_session([_scalars_result([node])])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/graph/search", params={"q": "test"})

            assert response.status_code == 200
            body = response.json()
            assert isinstance(body, list)
            assert len(body) == 1
            assert body[0]["id"] == str(node.id)
            assert body[0]["score"] == 1.0
        finally:
            app.dependency_overrides.clear()

    async def test_semantic_path_uses_embedding(self, test_settings):
        # When _get_embedding returns a vector, the route hits the raw SQL
        # path that returns (id, score) tuples from fetchall().
        match_id = str(uuid.uuid4())
        sql_result = MagicMock()
        sql_result.fetchall.return_value = [(match_id, 0.87)]
        db_session = _make_db_session([sql_result])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        with patch(
            "src.routes._get_embedding", new=AsyncMock(return_value=[0.1, 0.2, 0.3])
        ):
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.get("/api/graph/search", params={"q": "hello"})

                assert response.status_code == 200
                body = response.json()
                assert len(body) == 1
                assert body[0]["id"] == match_id
                assert body[0]["score"] == pytest.approx(0.87)
            finally:
                app.dependency_overrides.clear()

    async def test_missing_query_returns_422(self, test_settings):
        db_session = _make_db_session([])
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                # No `q` parameter at all → FastAPI rejects with 422
                response = await ac.get("/api/graph/search")

            assert response.status_code == 422
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# DELETE /api/memory/{id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestMemoryDeletionEndpoint:
    async def test_deletes_returns_204(self, test_settings):
        # Single-version, no children, no previous_version_id, not deleted.
        node = _make_node(deleted_at=None, previous_version_id=None, parent_id=None)

        # Route execute() call sequence:
        #   1) initial node lookup
        #   2) forward-walk select (no newer versions)
        #   3) child branches select
        #   4) bulk update
        db_session = _make_db_session(
            [
                _scalar_result(node),
                _scalars_result([]),  # forward walk: no children
                _scalars_result([]),  # child branches
                MagicMock(),  # update result (unused)
            ]
        )
        db_session.commit = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.delete(f"/api/memory/{node.id}")

            assert response.status_code == 204
            db_session.commit.assert_awaited()
        finally:
            app.dependency_overrides.clear()

    async def test_returns_404_for_missing_memory(self, test_settings):
        missing_id = str(uuid.uuid4())
        db_session = _make_db_session([_scalar_result(None)])
        db_session.commit = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.delete(f"/api/memory/{missing_id}")

            assert response.status_code == 404
            assert "not found" in response.json()["detail"].lower()
        finally:
            app.dependency_overrides.clear()

    async def test_returns_409_when_already_deleted(self, test_settings):
        already = _make_node(
            deleted_at=datetime(2026, 1, 1, tzinfo=UTC),
            previous_version_id=None,
            parent_id=None,
        )
        db_session = _make_db_session([_scalar_result(already)])
        db_session.commit = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.delete(f"/api/memory/{already.id}")

            assert response.status_code == 409
            assert "already deleted" in response.json()["detail"].lower()
        finally:
            app.dependency_overrides.clear()

    async def test_returns_422_for_invalid_uuid(self, test_settings):
        db_session = _make_db_session([])
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.delete("/api/memory/not-a-uuid")

            assert response.status_code == 422
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Client management (proxy to auth service)
# ---------------------------------------------------------------------------


_SAMPLE_CLIENT = {
    "client_id": "test-client",
    "client_name": "Test Client",
    "identity_type": "user",
    "tenant_id": "default",
    "default_scopes": ["memory:read"],
    "active": True,
    "created_at": "2026-01-01T00:00:00Z",
    "updated_at": "2026-01-02T00:00:00Z",
}


@pytest.mark.asyncio
class TestClientEndpoints:
    async def test_list_clients_degrades_when_auth_is_not_configured(self, test_settings):
        local_settings = Settings(
            db_host=test_settings.db_host,
            db_port=test_settings.db_port,
            db_name=test_settings.db_name,
            db_user=test_settings.db_user,
            db_password=test_settings.db_password,
            embedding_url=test_settings.embedding_url,
            mcp_server_url=test_settings.mcp_server_url,
            auth_service_url="",
            ui_tenant_id=test_settings.ui_tenant_id,
        )
        app.dependency_overrides[get_settings] = lambda: local_settings
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as ac:
                response = await ac.get("/api/clients")

            assert response.status_code == 503
            assert "auth service is not configured" in response.json()["detail"]
        finally:
            app.dependency_overrides.clear()

    async def test_list_clients_returns_proxied_response(self, test_settings):
        upstream = _mock_httpx_response(200, [_SAMPLE_CLIENT])
        patcher, _ = _patch_admin_httpx(upstream)

        app.dependency_overrides[get_settings] = lambda: test_settings
        with patcher:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.get("/api/clients")

                assert response.status_code == 200
                body = response.json()
                assert isinstance(body, list)
                assert body[0]["client_id"] == "test-client"
            finally:
                app.dependency_overrides.clear()

    async def test_list_clients_propagates_upstream_error(self, test_settings):
        upstream = _mock_httpx_response(503, {"detail": "auth service down"})
        patcher, _ = _patch_admin_httpx(upstream)

        app.dependency_overrides[get_settings] = lambda: test_settings
        with patcher:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.get("/api/clients")

                assert response.status_code == 503
                assert "auth service down" in response.json()["detail"]
            finally:
                app.dependency_overrides.clear()

    async def test_create_client_returns_201(self, test_settings):
        created = {
            **_SAMPLE_CLIENT, "identity_type": "service",
            "default_scopes": ["memory:read:project"],
            "client_secret": "supersecret", "api_key": "mh-dev-test",
        }
        upstream = _mock_httpx_response(201, created)
        patcher, _ = _patch_admin_httpx(upstream)

        app.dependency_overrides[get_settings] = lambda: test_settings
        app.dependency_overrides[get_db] = lambda: _make_db_session([_scalar_result(False)])
        with patcher:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.post(
                        "/api/clients",
                        json={
                            "client_id": "test-client",
                            "client_name": "Test Client",
                            "identity_type": "service",
                            "tenant_id": test_settings.ui_tenant_id,
                            "default_scopes": ["memory:read:project"],
                        },
                    )

                assert response.status_code == 201
                body = response.json()
                assert body["client_id"] == "test-client"
                assert body["client_secret"] == "supersecret"
            finally:
                app.dependency_overrides.clear()

    async def test_update_client_returns_200(self, test_settings):
        updated = {**_SAMPLE_CLIENT, "client_name": "Renamed"}
        upstream = _mock_httpx_response(200, updated)
        patcher, _ = _patch_admin_httpx(upstream)

        app.dependency_overrides[get_settings] = lambda: test_settings
        with patcher:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.patch(
                        "/api/clients/test-client",
                        json={"client_name": "Renamed"},
                    )

                assert response.status_code == 200
                assert response.json()["client_name"] == "Renamed"
            finally:
                app.dependency_overrides.clear()

    async def test_rotate_secret_returns_new_secret(self, test_settings):
        upstream = _mock_httpx_response(
            200, {
                **_SAMPLE_CLIENT, "identity_type": "service",
                "default_scopes": ["memory:read:project"],
                "client_secret": "rotated-secret", "api_key": "mh-dev-new",
            }
        )
        patcher, _ = _patch_admin_httpx(upstream)

        app.dependency_overrides[get_settings] = lambda: test_settings
        app.dependency_overrides[get_db] = lambda: _make_db_session([])
        with patcher:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.post("/api/clients/test-client/rotate-secret")

                assert response.status_code == 200
                body = response.json()
                assert body["client_secret"] == "rotated-secret"
            finally:
                app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Client tenant forwarding (#105)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestClientTenantForwarding:
    """Verify the BFF forwards ui_tenant_id to the auth admin API (#105)."""

    async def test_list_clients_forwards_tenant_id(self, test_settings):
        upstream = _mock_httpx_response(200, [_SAMPLE_CLIENT])
        patcher, mock_http = _patch_admin_httpx(upstream)

        app.dependency_overrides[get_settings] = lambda: test_settings
        with patcher:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    await ac.get("/api/clients")

                # The mock_http.request call should include params with tenant_id
                call_kwargs = mock_http.request.call_args
                assert call_kwargs is not None, "request() was not called"
                params = call_kwargs.kwargs.get("params", {})
                assert params.get("tenant_id") == test_settings.ui_tenant_id, (
                    f"Expected tenant_id={test_settings.ui_tenant_id!r} in params, got {params}"
                )
            finally:
                app.dependency_overrides.clear()

    async def test_create_client_forwards_tenant_id(self, test_settings):
        created = {
            **_SAMPLE_CLIENT, "identity_type": "service",
            "default_scopes": ["memory:read:project"],
            "client_secret": "s", "api_key": "mh-dev-abc",
        }
        upstream = _mock_httpx_response(201, created)
        patcher, mock_http = _patch_admin_httpx(upstream)

        app.dependency_overrides[get_settings] = lambda: test_settings
        app.dependency_overrides[get_db] = lambda: _make_db_session([_scalar_result(False)])
        with patcher:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    await ac.post(
                        "/api/clients",
                        json={
                            "client_id": "x",
                            "client_name": "X",
                            "tenant_id": test_settings.ui_tenant_id,
                            "identity_type": "service",
                            "default_scopes": ["memory:read:project"],
                        },
                    )

                params = mock_http.request.call_args.kwargs.get("params", {})
                assert params.get("tenant_id") == test_settings.ui_tenant_id
            finally:
                app.dependency_overrides.clear()

    async def test_update_client_forwards_tenant_id(self, test_settings):
        upstream = _mock_httpx_response(200, _SAMPLE_CLIENT)
        patcher, mock_http = _patch_admin_httpx(upstream)

        app.dependency_overrides[get_settings] = lambda: test_settings
        with patcher:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    await ac.patch(
                        "/api/clients/test-client",
                        json={"client_name": "Renamed"},
                    )

                params = mock_http.request.call_args.kwargs.get("params", {})
                assert params.get("tenant_id") == test_settings.ui_tenant_id
            finally:
                app.dependency_overrides.clear()

    async def test_rotate_secret_forwards_tenant_id(self, test_settings):
        upstream = _mock_httpx_response(
            200, {"client_id": "x", "client_secret": "s", "api_key": "mh-dev-a"}
        )
        patcher, mock_http = _patch_admin_httpx(upstream)

        app.dependency_overrides[get_settings] = lambda: test_settings
        with patcher:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    await ac.post("/api/clients/test-client/rotate-secret")

                params = mock_http.request.call_args.kwargs.get("params", {})
                assert params.get("tenant_id") == test_settings.ui_tenant_id
            finally:
                app.dependency_overrides.clear()

    async def test_rotate_api_key_forwards_tenant_id(self, test_settings):
        upstream = _mock_httpx_response(
            200, {"client_id": "x", "api_key": "mh-dev-a"}
        )
        patcher, mock_http = _patch_admin_httpx(upstream)

        app.dependency_overrides[get_settings] = lambda: test_settings
        with patcher:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    await ac.post("/api/clients/test-client/rotate-api-key")

                params = mock_http.request.call_args.kwargs.get("params", {})
                assert params.get("tenant_id") == test_settings.ui_tenant_id
            finally:
                app.dependency_overrides.clear()

    async def test_users_endpoint_forwards_tenant_id(self, test_settings):
        """GET /api/users sends tenant_id when fetching the client list."""
        upstream = _mock_httpx_response(200, [_SAMPLE_CLIENT])
        patcher, mock_http = _patch_admin_httpx(upstream)

        # The users endpoint also queries the DB for memory stats.
        stats_result = MagicMock()
        stats_result.fetchall.return_value = []
        db_session = _make_db_session([stats_result])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings
        with patcher:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    await ac.get("/api/users")

                params = mock_http.request.call_args.kwargs.get("params", {})
                assert params.get("tenant_id") == test_settings.ui_tenant_id
            finally:
                app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Curation rules
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestCurationRulesEndpoints:
    async def test_list_rules_returns_array(self, test_settings):
        rule = _make_rule()
        db_session = _make_db_session([_scalars_result([rule])])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/rules")

            assert response.status_code == 200
            body = response.json()
            assert len(body) == 1
            assert body[0]["id"] == str(rule.id)
            assert body[0]["tier"] == "regex"
        finally:
            app.dependency_overrides.clear()

    async def test_list_rules_accepts_filter_query_params(self, test_settings):
        # Filter params just narrow the SELECT; the test asserts the route
        # accepts them and returns whatever the mocked DB hands back.
        db_session = _make_db_session([_scalars_result([])])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get(
                    "/api/rules",
                    params={"tier": "regex", "enabled": "true", "layer": "user"},
                )

            assert response.status_code == 200
            assert response.json() == []
        finally:
            app.dependency_overrides.clear()

    async def test_create_rule_returns_201(self, test_settings):
        # The route does db.add + commit + refresh. We mock refresh to
        # populate id/created_at/updated_at on the in-memory CuratorRule
        # so the response model can serialize it.
        async def fake_refresh(obj):
            obj.id = uuid.uuid4()
            obj.created_at = datetime(2026, 1, 1, tzinfo=UTC)
            obj.updated_at = datetime(2026, 1, 1, tzinfo=UTC)

        db_session = AsyncMock()
        db_session.add = MagicMock()
        db_session.commit = AsyncMock()
        db_session.refresh = AsyncMock(side_effect=fake_refresh)

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.post(
                    "/api/rules",
                    json={
                        "name": "New rule",
                        "tier": "regex",
                        "action": "block",
                        "config": {"pattern": "secret"},
                    },
                )

            assert response.status_code == 201
            body = response.json()
            assert body["name"] == "New rule"
            assert body["tier"] == "regex"
            db_session.add.assert_called_once()
            db_session.commit.assert_awaited()
        finally:
            app.dependency_overrides.clear()

    async def test_get_rule_returns_detail(self, test_settings):
        rule = _make_rule()
        db_session = _make_db_session([_scalar_result(rule)])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get(f"/api/rules/{rule.id}")

            assert response.status_code == 200
            assert response.json()["id"] == str(rule.id)
        finally:
            app.dependency_overrides.clear()

    async def test_get_rule_returns_404_for_missing(self, test_settings):
        db_session = _make_db_session([_scalar_result(None)])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get(f"/api/rules/{uuid.uuid4()}")

            assert response.status_code == 404
        finally:
            app.dependency_overrides.clear()

    async def test_get_rule_returns_422_for_invalid_uuid(self, test_settings):
        db_session = _make_db_session([])
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/rules/not-a-uuid")

            assert response.status_code == 422
        finally:
            app.dependency_overrides.clear()

    async def test_update_rule_modifies_fields(self, test_settings):
        old_rule = _make_rule(enabled=True, priority=100)

        # capture the new rule passed to db.add() (add is synchronous in SQLAlchemy)
        captured_new_rule: list = []

        def capture_add(obj):
            captured_new_rule.append(obj)
            # Populate timestamps so _rule_to_response can serialise the new rule
            obj.created_at = datetime(2026, 1, 3, tzinfo=UTC)
            obj.updated_at = datetime(2026, 1, 3, tzinfo=UTC)

        db_session = AsyncMock()
        db_session.execute = AsyncMock(return_value=_scalar_result(old_rule))
        db_session.add = capture_add
        db_session.commit = AsyncMock()
        db_session.refresh = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.patch(
                    f"/api/rules/{old_rule.id}",
                    json={"enabled": False, "priority": 5},
                )

            assert response.status_code == 200
            # Old rule must be retired
            assert old_rule.is_current is False
            # A new rule must have been added
            assert len(captured_new_rule) == 1
            new_rule = captured_new_rule[0]
            assert new_rule.enabled is False
            assert new_rule.priority == 5
            assert new_rule.version == 2
            assert new_rule.previous_version_id == old_rule.id
            assert new_rule.is_current is True
            db_session.commit.assert_awaited()
        finally:
            app.dependency_overrides.clear()

    async def test_update_rule_returns_404_for_missing(self, test_settings):
        db_session = AsyncMock()
        db_session.execute = AsyncMock(return_value=_scalar_result(None))
        db_session.commit = AsyncMock()
        db_session.refresh = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.patch(
                    f"/api/rules/{uuid.uuid4()}", json={"enabled": False}
                )

            assert response.status_code == 404
        finally:
            app.dependency_overrides.clear()

    async def test_delete_rule_returns_204(self, test_settings):
        rule = _make_rule()

        db_session = AsyncMock()
        db_session.execute = AsyncMock(return_value=_scalar_result(rule))
        db_session.delete = AsyncMock()
        db_session.commit = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.delete(f"/api/rules/{rule.id}")

            assert response.status_code == 204
            db_session.delete.assert_awaited_once_with(rule)
            db_session.commit.assert_awaited()
        finally:
            app.dependency_overrides.clear()

    async def test_delete_rule_returns_404_for_missing(self, test_settings):
        db_session = AsyncMock()
        db_session.execute = AsyncMock(return_value=_scalar_result(None))
        db_session.delete = AsyncMock()
        db_session.commit = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.delete(f"/api/rules/{uuid.uuid4()}")

            assert response.status_code == 404
        finally:
            app.dependency_overrides.clear()

    async def test_delete_rule_returns_409_for_non_current(self, test_settings):
        """DELETE on a superseded (is_current=False) version must return 409."""
        rule = _make_rule(is_current=False)

        db_session = AsyncMock()
        db_session.execute = AsyncMock(return_value=_scalar_result(rule))
        db_session.delete = AsyncMock()
        db_session.commit = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.delete(f"/api/rules/{rule.id}")

            assert response.status_code == 409
            db_session.delete.assert_not_called()
            db_session.commit.assert_not_awaited()
        finally:
            app.dependency_overrides.clear()

    async def test_update_rule_noop_returns_200_without_new_version(self, test_settings):
        """PATCH with only edited_by (no content fields) must not create a new version."""
        old_rule = _make_rule(enabled=True)

        db_session = AsyncMock()
        db_session.execute = AsyncMock(return_value=_scalar_result(old_rule))
        db_session.add = MagicMock()
        db_session.commit = AsyncMock()
        db_session.refresh = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.patch(
                    f"/api/rules/{old_rule.id}",
                    json={"edited_by": "someone"},
                )

            assert response.status_code == 200
            # No new version created
            db_session.add.assert_not_called()
            db_session.commit.assert_not_awaited()
            # is_current flag on old rule must be untouched
            assert old_rule.is_current is True
        finally:
            app.dependency_overrides.clear()

    async def test_update_rule_returns_409_for_non_current(self, test_settings):
        """PATCH on a superseded version must return 409."""
        old_rule = _make_rule(is_current=False)

        db_session = AsyncMock()
        db_session.execute = AsyncMock(return_value=_scalar_result(old_rule))
        db_session.commit = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.patch(
                    f"/api/rules/{old_rule.id}", json={"enabled": False}
                )

            assert response.status_code == 409
            db_session.commit.assert_not_awaited()
        finally:
            app.dependency_overrides.clear()

    async def test_get_rule_history_returns_version_chain(self, test_settings):
        """GET /api/rules/{id}/history returns versions newest-first."""
        v1 = _make_rule(version=1, is_current=False, previous_version_id=None, edited_by=None)
        v2_id = uuid.uuid4()
        v2 = _make_rule(
            id=v2_id,
            version=2,
            is_current=True,
            previous_version_id=v1.id,
            edited_by="dashboard-operator",
        )

        # Build row-like objects that match the CTE's SELECT columns.
        class _Row:
            def __init__(self, rule):
                self.id = rule.id
                self.version = rule.version
                self.is_current = rule.is_current
                self.name = rule.name
                self.edited_by = rule.edited_by
                self.created_at = rule.created_at
                self.tenant_id = rule.tenant_id
                self.layer = rule.layer
                self.owner_id = rule.owner_id

        execute_calls = [
            # Call 1: seed check (scalar_one_or_none)
            _scalar_result(v2),
            # Call 2: recursive CTE returns the full chain, newest-first
            _fetchall_result([_Row(v2), _Row(v1)]),
        ]

        db_session = _make_db_session(execute_calls)
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get(
                    f"/api/rules/{v2_id}/history",
                    headers={"x-admin-key": test_settings.admin_key},
                )

            assert response.status_code == 200
            body = response.json()
            assert len(body) == 2
            # newest first
            assert body[0]["version"] == 2
            assert body[0]["is_current"] is True
            assert body[0]["edited_by"] is None
            assert body[1]["version"] == 1
            assert body[1]["is_current"] is False
            assert body[1]["edited_by"] is None
        finally:
            app.dependency_overrides.clear()

    async def test_get_rule_history_returns_404_for_missing(self, test_settings):
        db_session = _make_db_session([_scalar_result(None)])
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get(
                    f"/api/rules/{uuid.uuid4()}/history",
                    headers={"x-admin-key": test_settings.admin_key},
                )

            assert response.status_code == 404
        finally:
            app.dependency_overrides.clear()

    async def test_get_rule_history_returns_422_for_invalid_uuid(self, test_settings):
        db_session = _make_db_session([])
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get(
                    "/api/rules/not-a-uuid/history",
                    headers={"x-admin-key": test_settings.admin_key},
                )

            assert response.status_code == 422
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Contradictions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestContradictionsEndpoints:
    async def test_list_returns_reports(self, test_settings):
        report = _make_contradiction()
        db_session = _make_db_session([_scalars_result([report])])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/contradictions")

            assert response.status_code == 200
            body = response.json()
            assert len(body) == 1
            assert body[0]["id"] == str(report.id)
            assert body[0]["resolved"] is False
        finally:
            app.dependency_overrides.clear()

    async def test_list_accepts_filter_params(self, test_settings):
        db_session = _make_db_session([_scalars_result([])])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get(
                    "/api/contradictions",
                    params={
                        "resolved": "false",
                        "min_confidence": "0.5",
                        "max_confidence": "1.0",
                    },
                )

            assert response.status_code == 200
            assert response.json() == []
        finally:
            app.dependency_overrides.clear()

    async def test_stats_returns_aggregated_counts(self, test_settings):
        # Five sequential SELECT count() calls: total, unresolved, high, medium, low.
        db_session = _make_db_session(
            [
                _scalar_result(10),  # total
                _scalar_result(4),  # unresolved
                _scalar_result(3),  # high
                _scalar_result(5),  # medium
                _scalar_result(2),  # low
            ]
        )

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/contradictions/stats")

            assert response.status_code == 200
            body = response.json()
            assert body == {
                "total": 10,
                "unresolved": 4,
                "high_confidence": 3,
                "medium_confidence": 5,
                "low_confidence": 2,
            }
        finally:
            app.dependency_overrides.clear()

    async def test_resolve_contradiction_sets_resolved(self, test_settings):
        report = _make_contradiction(resolved=False, resolved_at=None)
        memory = _make_node(owner_id="other", actor_id="other", driver_id="other")

        db_session = AsyncMock()
        db_session.execute = AsyncMock(return_value=_review_result(report, memory))
        db_session.commit = AsyncMock()
        db_session.rollback = AsyncMock()
        db_session.refresh = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async def apply_review(*_args, **kwargs):
                report.resolved = kwargs["resolved"]
                report.resolved_at = datetime.now(UTC) if report.resolved else None
                return report, memory

            with patch("src.routes.review_contradiction", new_callable=AsyncMock,
                       side_effect=apply_review) as review:
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                    response = await ac.patch(
                        f"/api/contradictions/{report.id}", json={"resolved": True}
                    )

            assert response.status_code == 200
            assert report.resolved is True
            assert report.resolved_at is not None
            db_session.commit.assert_awaited()
            db_session.rollback.assert_not_awaited()
            review.assert_awaited_once_with(
                report.id,
                db_session,
                resolved=True,
                actor_id="test-user",
                tenant_id="default",
                live=True,
                authorize=ANY,
                commit=False,
            )
        finally:
            app.dependency_overrides.clear()

    async def test_unresolve_contradiction_clears_resolved_at(self, test_settings):
        report = _make_contradiction(
            resolved=True, resolved_at=datetime(2026, 1, 1, tzinfo=UTC)
        )
        memory = _make_node(owner_id="other", actor_id="other", driver_id="other")

        db_session = AsyncMock()
        db_session.execute = AsyncMock(return_value=_review_result(report, memory))
        db_session.commit = AsyncMock()
        db_session.rollback = AsyncMock()
        db_session.refresh = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async def apply_review(*_args, **kwargs):
                report.resolved = kwargs["resolved"]
                report.resolved_at = datetime.now(UTC) if report.resolved else None
                return report, memory

            with patch("src.routes.review_contradiction", new_callable=AsyncMock,
                       side_effect=apply_review) as review:
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                    response = await ac.patch(
                        f"/api/contradictions/{report.id}", json={"resolved": False}
                    )

            assert response.status_code == 200
            assert report.resolved is False
            assert report.resolved_at is None
            review.assert_awaited_once_with(
                report.id,
                db_session,
                resolved=False,
                actor_id="test-user",
                tenant_id="default",
                live=True,
                authorize=ANY,
                commit=False,
            )
        finally:
            app.dependency_overrides.clear()

    async def test_contradiction_audit_failure_rolls_back_mutation(self, test_settings):
        report = _make_contradiction(resolved=False, resolved_at=None)
        memory = _make_node(owner_id="other", actor_id="other", driver_id="other")

        db_session = AsyncMock()
        db_session.execute = AsyncMock(return_value=_review_result(report, memory))
        db_session.commit = AsyncMock()
        db_session.rollback = AsyncMock()
        db_session.refresh = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            with (
                patch("src.routes.review_contradiction", new_callable=AsyncMock,
                      return_value=(report, memory)),
                patch("src.routes._record_human_audit", side_effect=RuntimeError("audit failed")),
                pytest.raises(RuntimeError, match="audit failed"),
            ):
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                    await ac.patch(f"/api/contradictions/{report.id}", json={"resolved": True})

            db_session.commit.assert_not_awaited()
            db_session.rollback.assert_awaited_once()
            db_session.refresh.assert_not_awaited()
        finally:
            app.dependency_overrides.clear()

    async def test_update_contradiction_returns_404_for_missing(self, test_settings):
        db_session = AsyncMock()
        db_session.execute = AsyncMock(return_value=_review_result(None))
        db_session.commit = AsyncMock()
        db_session.refresh = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.patch(
                    f"/api/contradictions/{uuid.uuid4()}", json={"resolved": True}
                )

            assert response.status_code == 404
        finally:
            app.dependency_overrides.clear()

    async def test_update_contradiction_returns_422_for_invalid_uuid(self, test_settings):
        db_session = _make_db_session([])
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.patch(
                    "/api/contradictions/not-a-uuid", json={"resolved": True}
                )

            assert response.status_code == 422
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Phase 6 (#46): BFF tenant filtering
#
# These tests pin the contract that every BFF SQL query on a tenant-scoped
# table (memory_nodes, memory_relationships, contradiction_reports,
# curator_rules) is filtered by ``settings.ui_tenant_id``. They do not
# exercise real SQLite/Postgres: the DB is still mocked session-level, but
# every statement passed to execute() is captured and its compiled SQL is
# inspected for the expected tenant_id literal.
#
# For "cross-tenant returns 404" behaviour the DB mock simply returns None
# as if the row did not exist -- this is exactly what the real DB would
# return once the WHERE clause is applied -- and the route handler's
# existing 404 branch fires.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTenantFiltering:
    """Phase 6 cross-tenant route tests (#46).

    Conventions:
    - ``tenant_b`` is the "other" tenant the operator should never see.
    - Same-tenant positive tests use the default ``test_settings`` fixture
      so they also serve as regression coverage for the happy path.
    - Cross-tenant tests build a fresh Settings with ``ui_tenant_id="tenant_b"``
      to simulate a UI deployment configured for a different tenant.
    """

    # ---- memory detail ---------------------------------------------------

    async def test_get_memory_cross_tenant_returns_404(self):
        """A memory that exists only in tenant_a is invisible to tenant_b.

        We simulate this by returning None from the mocked session (which
        is exactly what the tenant-scoped SELECT would do if the row is in
        a different tenant), then confirm the route returns 404 and that
        the SELECT it issued was scoped to tenant_b.
        """
        settings = _make_settings(tenant_id="tenant_b")
        memory_id = str(uuid.uuid4())
        db_session = _make_db_session([_scalar_result(None)])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get(f"/api/memory/{memory_id}")

            assert response.status_code == 404
            assert _statement_mentions_tenant_filter(
                db_session.executed_statements[0], "tenant_b"
            )
        finally:
            app.dependency_overrides.clear()

    async def test_get_memory_same_tenant_returns_data(self, test_settings):
        """Sanity check: when tenant matches, the existing happy path works."""
        node = _make_node()
        db_session = _make_db_session(
            [_scalar_result(node), _scalar_result(0), _scalars_result([])]
        )

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get(f"/api/memory/{node.id}")

            assert response.status_code == 200
            assert response.json()["id"] == str(node.id)
            # Every ORM SELECT in the handler should carry the default tenant.
            for stmt in db_session.executed_statements:
                assert _statement_mentions_tenant_filter(stmt, "default")
        finally:
            app.dependency_overrides.clear()

    # ---- memory history --------------------------------------------------

    async def test_get_memory_history_forwards_tenant_to_service(self, test_settings):
        """The BFF passes ``settings.ui_tenant_id`` to the service function.

        Phase 4 made ``tenant_id`` a required keyword-only arg on
        get_memory_history(); this test pins the BFF wire-up so a future
        refactor can't silently drop it.
        """
        memory_id = uuid.uuid4()
        service_result = {
            "versions": [],
            "total_versions": 0,
            "has_more": False,
            "offset": 0,
        }
        db_session = _make_db_session([_scalar_result(_make_node(id=memory_id))])
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: test_settings

        with patch(
            "memoryhub_core.services.memory_views.get_memory_history",
            new=AsyncMock(return_value=service_result),
        ) as mock_service:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.get(f"/api/memory/{memory_id}/history")

                assert response.status_code == 200
                mock_service.assert_awaited_once()
                kwargs = mock_service.await_args.kwargs
                assert kwargs["tenant_id"] == "default"
                assert kwargs["memory_id"] == memory_id
            finally:
                app.dependency_overrides.clear()

    async def test_get_memory_history_cross_tenant_returns_404(self):
        """Cross-tenant history lookups propagate MemoryNotFoundError -> 404."""
        from memoryhub_core.services.exceptions import MemoryNotFoundError

        settings = _make_settings(tenant_id="tenant_b")
        memory_id = uuid.uuid4()
        db_session = _make_db_session([_scalar_result(None)])
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        with patch(
            "memoryhub_core.services.memory_views.get_memory_history",
            new=AsyncMock(side_effect=MemoryNotFoundError(memory_id)),
        ) as mock_service:
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.get(f"/api/memory/{memory_id}/history")

                assert response.status_code == 404
                # The object-level guard rejects the foreign row before
                # calling the history service at all.
                mock_service.assert_not_awaited()
            finally:
                app.dependency_overrides.clear()

    # ---- memory delete ---------------------------------------------------

    async def test_delete_memory_cross_tenant_returns_404(self):
        settings = _make_settings(tenant_id="tenant_b")
        memory_id = str(uuid.uuid4())
        db_session = _make_db_session([_scalar_result(None)])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.delete(f"/api/memory/{memory_id}")

            assert response.status_code == 404
            assert _statement_mentions_tenant_filter(
                db_session.executed_statements[0], "tenant_b"
            )
        finally:
            app.dependency_overrides.clear()

    # ---- graph -----------------------------------------------------------

    async def test_graph_cross_tenant_excludes_nodes_and_edges(self):
        """Every SELECT in /api/graph (nodes + relationships) carries tenant_b.

        A cross-tenant deployment sees an empty graph for this test because
        the mocked DB returns no nodes, which short-circuits the relationship
        query. But the node SELECT itself must still be tenant-scoped -- we
        assert that via the compiled SQL so a future refactor that drops
        the WHERE clause gets caught.
        """
        settings = _make_settings(tenant_id="tenant_b")
        db_session = _make_db_session([_scalars_result([])])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/graph")

            assert response.status_code == 200
            body = response.json()
            assert body == {"nodes": [], "edges": []}
            assert _statement_mentions_tenant_filter(
                db_session.executed_statements[0], "tenant_b"
            )
        finally:
            app.dependency_overrides.clear()

    async def test_graph_cross_tenant_relationship_query_is_tenant_scoped(self):
        """When nodes exist, the relationship SELECT must also carry tenant_b.

        This is the belt-and-suspenders check on MemoryRelationship filtering
        -- we force the relationship path to run by returning a node and
        then inspect both captured statements.
        """
        settings = _make_settings(tenant_id="tenant_b")
        node = _make_node(tenant_id="tenant_b")
        db_session = _make_db_session(
            [
                _scalars_result([node]),  # MemoryNode select
                _scalars_result([]),  # MemoryRelationship select
            ]
        )

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/graph")

            assert response.status_code == 200
            assert len(db_session.executed_statements) == 2
            for stmt in db_session.executed_statements:
                assert _statement_mentions_tenant_filter(stmt, "tenant_b"), (
                    f"Statement not tenant-scoped: {stmt}"
                )
        finally:
            app.dependency_overrides.clear()

    # ---- graph search ----------------------------------------------------

    async def test_graph_search_cross_tenant_excludes_results(self):
        """The text-fallback ilike SELECT is tenant-scoped.

        embedding_url is empty so the route takes the ORM ilike branch,
        which is easy to inspect via _statement_mentions_tenant_filter.
        The raw-SQL vector branch is covered by the bind-params check in
        the companion test below.
        """
        settings = _make_settings(tenant_id="tenant_b")
        db_session = _make_db_session([_scalars_result([])])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/graph/search", params={"q": "hello"})

            assert response.status_code == 200
            assert response.json() == []
            assert _statement_mentions_tenant_filter(
                db_session.executed_statements[0], "tenant_b"
            )
        finally:
            app.dependency_overrides.clear()

    async def test_graph_search_vector_path_passes_tenant_bind(self):
        """Vector search keeps tenant and role predicates in the SQL query."""
        settings = _make_settings(tenant_id="tenant_b")

        # Custom session mock that captures both statement and params.
        session = AsyncMock()
        session.captured_calls = []

        async def _execute(stmt, params=None, *args, **kwargs):
            session.captured_calls.append((stmt, params))
            r = MagicMock()
            r.fetchall.return_value = []
            return r

        session.execute = _execute

        app.dependency_overrides[get_db] = lambda: session
        app.dependency_overrides[get_settings] = lambda: settings

        with patch(
            "src.routes._get_embedding", new=AsyncMock(return_value=[0.1, 0.2, 0.3])
        ):
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.get("/api/graph/search", params={"q": "hello"})

                assert response.status_code == 200
                assert len(session.captured_calls) == 1
                stmt, params = session.captured_calls[0]
                assert _statement_mentions_tenant_filter(stmt, "tenant_b")
                assert "scope" in str(stmt)
            finally:
                app.dependency_overrides.clear()

    # ---- stats -----------------------------------------------------------

    async def test_stats_cross_tenant_counts_exclude_other_tenant(self):
        """All three memory_nodes queries in /api/stats must be tenant-scoped.

        The route runs: total count, scope breakdown, recent activity.
        Zero counts from a cross-tenant mock prove the DB path short-
        circuits on empty but the SQL inspection proves the filter was
        actually in the WHERE clause.
        """
        settings = _make_settings(tenant_id="tenant_b")

        total_result = _scalar_result(0)
        scope_result = MagicMock()
        scope_result.fetchall.return_value = []
        recent_result = _scalars_result([])

        db_session = _make_db_session([total_result, scope_result, recent_result])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        # Patch MCP health probe (same pattern as TestStatsEndpoint).
        with patch("src.routes.httpx.AsyncClient") as mock_client_cls:
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_http = AsyncMock()
            mock_http.__aenter__ = AsyncMock(return_value=mock_http)
            mock_http.__aexit__ = AsyncMock(return_value=None)
            mock_http.get = AsyncMock(return_value=mock_resp)
            mock_client_cls.return_value = mock_http

            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.get("/api/stats")

                assert response.status_code == 200
                body = response.json()
                assert body["total_memories"] == 0
                assert body["scope_counts"] == []
                assert body["recent_activity"] == []
                assert len(db_session.executed_statements) == 3
                for stmt in db_session.executed_statements:
                    assert _statement_mentions_tenant_filter(stmt, "tenant_b"), (
                        f"Stats statement missed tenant filter: {stmt}"
                    )
            finally:
                app.dependency_overrides.clear()

    # ---- curation rules --------------------------------------------------

    async def test_list_rules_cross_tenant_excludes_other_tenant(self):
        settings = _make_settings(tenant_id="tenant_b")
        db_session = _make_db_session([_scalars_result([])])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/rules")

            assert response.status_code == 200
            assert response.json() == []
            assert _statement_mentions_tenant_filter(
                db_session.executed_statements[0], "tenant_b"
            )
        finally:
            app.dependency_overrides.clear()

    async def test_create_rule_stamps_configured_tenant_id(self):
        """POST /api/rules populates tenant_id from settings.ui_tenant_id.

        We capture the CuratorRule instance passed to db.add() and assert
        its tenant_id matches the configured UI tenant. This pins the
        write path so the BFF never leaks a rule into another tenant's
        namespace by omission.
        """
        settings = _make_settings(tenant_id="tenant_b")

        captured: dict = {}

        def _capture_add(obj):
            captured["rule"] = obj

        async def _fake_refresh(obj):
            obj.id = uuid.uuid4()
            obj.created_at = datetime(2026, 1, 1, tzinfo=UTC)
            obj.updated_at = datetime(2026, 1, 1, tzinfo=UTC)

        db_session = AsyncMock()
        db_session.add = MagicMock(side_effect=_capture_add)
        db_session.commit = AsyncMock()
        db_session.refresh = AsyncMock(side_effect=_fake_refresh)

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.post(
                    "/api/rules",
                    json={
                        "name": "Tenant-B rule",
                        "tier": "regex",
                        "action": "block",
                        "config": {"pattern": "secret"},
                    },
                )

            assert response.status_code == 201
            assert "rule" in captured, "db.add() was not called"
            assert captured["rule"].tenant_id == "tenant_b"
        finally:
            app.dependency_overrides.clear()

    async def test_get_rule_cross_tenant_returns_404(self):
        settings = _make_settings(tenant_id="tenant_b")
        db_session = _make_db_session([_scalar_result(None)])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get(f"/api/rules/{uuid.uuid4()}")

            assert response.status_code == 404
            assert _statement_mentions_tenant_filter(
                db_session.executed_statements[0], "tenant_b"
            )
        finally:
            app.dependency_overrides.clear()

    async def test_update_rule_cross_tenant_returns_404(self):
        settings = _make_settings(tenant_id="tenant_b")
        db_session = _make_db_session([_scalar_result(None)])
        db_session.commit = AsyncMock()
        db_session.refresh = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.patch(
                    f"/api/rules/{uuid.uuid4()}", json={"enabled": False}
                )

            assert response.status_code == 404
            assert _statement_mentions_tenant_filter(
                db_session.executed_statements[0], "tenant_b"
            )
        finally:
            app.dependency_overrides.clear()

    async def test_delete_rule_cross_tenant_returns_404(self):
        settings = _make_settings(tenant_id="tenant_b")
        db_session = _make_db_session([_scalar_result(None)])
        db_session.delete = AsyncMock()
        db_session.commit = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.delete(f"/api/rules/{uuid.uuid4()}")

            assert response.status_code == 404
            assert _statement_mentions_tenant_filter(
                db_session.executed_statements[0], "tenant_b"
            )
            db_session.delete.assert_not_called()
        finally:
            app.dependency_overrides.clear()

    # ---- contradictions --------------------------------------------------

    async def test_list_contradictions_cross_tenant_excludes_other_tenant(self):
        settings = _make_settings(tenant_id="tenant_b")
        db_session = _make_db_session([_scalars_result([])])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/contradictions")

            assert response.status_code == 200
            assert response.json() == []
            assert _statement_mentions_tenant_filter(
                db_session.executed_statements[0], "tenant_b"
            )
        finally:
            app.dependency_overrides.clear()

    async def test_contradiction_stats_cross_tenant(self):
        """All five aggregation queries must be tenant-scoped."""
        settings = _make_settings(tenant_id="tenant_b")
        db_session = _make_db_session(
            [
                _scalar_result(0),  # total
                _scalar_result(0),  # unresolved
                _scalar_result(0),  # high
                _scalar_result(0),  # medium
                _scalar_result(0),  # low
            ]
        )

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/api/contradictions/stats")

            assert response.status_code == 200
            assert response.json() == {
                "total": 0,
                "unresolved": 0,
                "high_confidence": 0,
                "medium_confidence": 0,
                "low_confidence": 0,
            }
            assert len(db_session.executed_statements) == 5
            for stmt in db_session.executed_statements:
                assert _statement_mentions_tenant_filter(stmt, "tenant_b"), (
                    f"Contradiction-stats statement missed tenant filter: {stmt}"
                )
        finally:
            app.dependency_overrides.clear()

    async def test_update_contradiction_cross_tenant_returns_404(self):
        settings = _make_settings(tenant_id="tenant_b")
        db_session = _make_db_session([_review_result(None)])
        db_session.commit = AsyncMock()
        db_session.refresh = AsyncMock()

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.patch(
                    f"/api/contradictions/{uuid.uuid4()}", json={"resolved": True}
                )

            assert response.status_code == 404
            assert _statement_mentions_tenant_filter(
                db_session.executed_statements[0], "tenant_b"
            )
        finally:
            app.dependency_overrides.clear()

    # ---- users roster ----------------------------------------------------

    async def test_list_users_local_db_query_is_tenant_scoped(self):
        """The memory_nodes aggregation in /api/users is tenant-scoped.

        The auth /admin/clients proxy is intentionally not tenant-scoped
        yet (see the comment block on /api/clients), but the local DB
        query absolutely must be, or cross-tenant owner_ids would leak
        into the users roster.
        """
        settings = _make_settings(tenant_id="tenant_b")

        stats_result = MagicMock()
        stats_result.fetchall.return_value = []
        db_session = _make_db_session([stats_result])

        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings
        # Only a User gets per-person stats; an Admin's roster runs no stats query (#667).
        app.dependency_overrides[get_access] = lambda: Access(
            principal=Principal("test-user", "user", "tenant_b"), agents={"test-client"},
        )

        # An unavailable Auth service must not produce a partial roster.
        with patch(
            "src.routes._admin_request",
            new=AsyncMock(side_effect=HTTPException(status_code=503, detail="auth down")),
        ):
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as ac:
                    response = await ac.get("/api/users")

                assert response.status_code == 503
                assert _statement_mentions_tenant_filter(
                    db_session.executed_statements[0], "tenant_b"
                )
            finally:
                app.dependency_overrides.clear()
