"""Tests for manage_project tool (#166).

Exercises the consolidated project management tool: list, create, describe,
add_member, remove_member actions. Uses monkeypatching to avoid DB access.
"""

from __future__ import annotations

import inspect

import pytest
from fastmcp.exceptions import ToolError

from src.core.authz import AuthenticationError
from src.tools.manage_project import manage_project

_CLAIMS = {"sub": "wjackson", "tenant_id": "default", "scopes": ["memory:admin"]}
_GOVERNANCE = "memoryhub_core.services.project_governance"


@pytest.fixture(autouse=True)
def mock_auth(monkeypatch):
    """Provide a default authenticated session."""
    monkeypatch.setattr(
        "src.tools.manage_project.get_claims_from_context",
        lambda: _CLAIMS,
    )


# ---------------------------------------------------------------------------
# Structural / decoration tests
# ---------------------------------------------------------------------------


def test_is_decorated():
    assert hasattr(manage_project, "__fastmcp__")


def test_is_async():
    assert inspect.iscoroutinefunction(manage_project)


def test_has_action_parameter():
    sig = inspect.signature(manage_project)
    assert "action" in sig.parameters


# ---------------------------------------------------------------------------
# Validation tests (no DB needed)
# ---------------------------------------------------------------------------


class TestValidation:
    async def test_rejects_unauthenticated(self, monkeypatch):
        def raise_auth():
            raise AuthenticationError("no session")

        monkeypatch.setattr(
            "src.tools.manage_project.get_claims_from_context", raise_auth,
        )
        with pytest.raises(ToolError, match="No authenticated session"):
            await manage_project(action="list")

    async def test_rejects_invalid_action(self):
        with pytest.raises(ToolError, match="Invalid action"):
            await manage_project(action="nope")

    async def test_create_requires_project_name(self):
        with pytest.raises(ToolError, match="requires a project_name"):
            await manage_project(action="create")

    async def test_describe_requires_project_name(self):
        with pytest.raises(ToolError, match="requires a project_name"):
            await manage_project(action="describe")

    async def test_add_member_requires_project_name(self):
        with pytest.raises(ToolError, match="requires a project_name"):
            await manage_project(action="add_member", user_id="someone")

    async def test_add_member_requires_user_id(self):
        with pytest.raises(ToolError, match="requires a user_id"):
            await manage_project(action="add_member", project_name="proj")

    async def test_remove_member_requires_user_id(self):
        with pytest.raises(ToolError, match="requires a user_id"):
            await manage_project(action="remove_member", project_name="proj")

    async def test_list_rejects_invalid_filter(self):
        with pytest.raises(ToolError, match="Invalid filter value"):
            await manage_project(action="list", filter="bogus")

    async def test_add_member_rejects_invalid_role(self):
        with pytest.raises(ToolError, match="Invalid role"):
            await manage_project(
                action="add_member", project_name="p", user_id="u", role="boss",
            )


# ---------------------------------------------------------------------------
# Action handler tests (mock the DB layer)
# ---------------------------------------------------------------------------


class TestListAction:
    async def test_list_mine(self, monkeypatch):
        async def fake_list(session, tenant_id, user_id, include_all_open):
            assert not include_all_open
            return [{"name": "proj-a", "description": None, "memory_count": 5}]

        monkeypatch.setattr(
            "src.tools.manage_project.list_projects_for_tenant", fake_list,
        )
        monkeypatch.setattr(
            "src.tools.manage_project.get_db_session",
            _fake_db_session,
        )
        monkeypatch.setattr(
            "src.tools.manage_project.release_db_session",
            _fake_release,
        )

        result = await manage_project(action="list")
        assert result["total"] == 1
        assert result["projects"][0]["name"] == "proj-a"

    async def test_list_all(self, monkeypatch):
        async def fake_list(session, tenant_id, user_id, include_all_open):
            assert include_all_open
            return []

        monkeypatch.setattr(
            "src.tools.manage_project.list_projects_for_tenant", fake_list,
        )
        monkeypatch.setattr(
            "src.tools.manage_project.get_db_session", _fake_db_session,
        )
        monkeypatch.setattr(
            "src.tools.manage_project.release_db_session", _fake_release,
        )

        result = await manage_project(action="list", filter="all")
        assert result["total"] == 0


class TestCreateAction:
    """Create goes through project governance with the agent as actor."""

    async def test_create_success(self, monkeypatch):
        class FakeProject:
            name = "new-proj"
            description = "A new project"
            invite_only = False
            created_by = "wjackson"

        seen = {}

        async def fake_create(session, actor, name, *, description, invite_only):
            seen.update(actor=actor, name=name, description=description, invite_only=invite_only)
            return FakeProject()

        monkeypatch.setattr(_GOVERNANCE + ".create_project", fake_create)
        monkeypatch.setattr("src.tools.manage_project.get_db_session", _fake_db_session)
        monkeypatch.setattr("src.tools.manage_project.release_db_session", _fake_release)

        result = await manage_project(
            action="create", project_name="new-proj", description="A new project",
        )
        assert result["project"]["name"] == "new-proj"
        assert "created" in result["message"].lower()
        actor = seen["actor"]
        assert (actor.actor_id, actor.tenant_id, actor.administers, actor.via) == (
            "wjackson", "default", True, "mcp")
        assert seen["name"] == "new-proj"

    async def test_create_duplicate(self, monkeypatch):
        from memoryhub_core.exceptions import ProjectAlreadyExistsError

        async def fake_create(session, actor, name, **kwargs):
            raise ProjectAlreadyExistsError("existing")

        monkeypatch.setattr(_GOVERNANCE + ".create_project", fake_create)
        monkeypatch.setattr("src.tools.manage_project.get_db_session", _fake_db_session)
        monkeypatch.setattr("src.tools.manage_project.release_db_session", _fake_release)

        with pytest.raises(ToolError, match="already exists"):
            await manage_project(action="create", project_name="existing")

    async def test_create_requires_admin_scope(self, monkeypatch):
        monkeypatch.setattr("src.tools.manage_project.get_claims_from_context", lambda: {
            "sub": "wjackson", "tenant_id": "default", "scopes": ["memory:write"],
        })
        with pytest.raises(ToolError, match="memory:admin"):
            await manage_project(action="create", project_name="new-proj")


class TestDescribeAction:
    async def test_describe_success(self, monkeypatch):
        from datetime import UTC, datetime

        class FakeProject:
            name = "my-proj"
            tenant_id = "default"
            description = "Test project"
            invite_only = False
            created_at = datetime(2026, 4, 1, tzinfo=UTC)
            created_by = "admin"

        async def fake_members(session, project_name):
            return [{"user_id": "wjackson", "role": "admin", "joined_at": "2026-04-01T00:00:00+00:00"}]

        async def fake_get_project(session, name):
            return FakeProject()

        async def fake_counts(session, tenant_id, names):
            return {"my-proj": 42}

        monkeypatch.setattr("src.tools.manage_project.get_project_members", fake_members)
        monkeypatch.setattr("src.tools.manage_project.get_project", fake_get_project)
        monkeypatch.setattr("src.tools.manage_project._get_membership", _fake_return(object()))
        monkeypatch.setattr("src.tools.manage_project.memory_counts", fake_counts)
        monkeypatch.setattr("src.tools.manage_project.get_db_session", _fake_db_session)
        monkeypatch.setattr("src.tools.manage_project.release_db_session", _fake_release)

        result = await manage_project(action="describe", project_name="my-proj")
        assert result["project"]["name"] == "my-proj"
        assert result["project"]["memory_count"] == 42
        assert result["total_members"] == 1
        assert result["members"][0]["user_id"] == "wjackson"

    async def test_describe_not_found(self, monkeypatch):
        from memoryhub_core.services.exceptions import ProjectNotFoundError

        async def fake_members(session, project_name):
            raise ProjectNotFoundError(project_name)

        monkeypatch.setattr("src.tools.manage_project.get_project_members", fake_members)
        monkeypatch.setattr("src.tools.manage_project.get_db_session", _fake_db_session)
        monkeypatch.setattr("src.tools.manage_project.release_db_session", _fake_release)

        with pytest.raises(ToolError, match="not found"):
            await manage_project(action="describe", project_name="ghost")


class TestAddMemberAction:
    """Membership rules live in project governance; the tool maps its answers."""

    @pytest.fixture(autouse=True)
    def db(self, monkeypatch):
        monkeypatch.setattr("src.tools.manage_project.get_db_session", _fake_db_session)
        monkeypatch.setattr("src.tools.manage_project.release_db_session", _fake_release)

    @pytest.mark.parametrize("role", ["member", "admin", "viewer", "owner"])
    async def test_every_project_role_reaches_governance(self, monkeypatch, role):
        seen = {}

        async def fake_add(session, actor, name, user_id, role):
            seen.update(actor=actor, args=(name, user_id, role))
            return True

        monkeypatch.setattr(_GOVERNANCE + ".add_member", fake_add)
        result = await manage_project(action="add_member", project_name="proj", user_id="newguy", role=role)
        assert seen["args"] == ("proj", "newguy", role)
        assert (seen["actor"].actor_id, seen["actor"].administers, seen["actor"].via) == ("wjackson", True, "mcp")
        assert f"as {role}" in result["message"]

    async def test_add_member_requires_admin_scope(self, monkeypatch):
        monkeypatch.setattr("src.tools.manage_project.get_claims_from_context", lambda: {
            "sub": "wjackson", "tenant_id": "default", "scopes": ["memory:write"],
        })
        monkeypatch.setattr(_GOVERNANCE + ".add_member", _fail("governance must not be reached"))
        with pytest.raises(ToolError, match="memory:admin"):
            await manage_project(action="add_member", project_name="proj", user_id="newguy")

    async def test_refusal_from_governance(self, monkeypatch):
        from memoryhub_core.exceptions import ProjectAccessDeniedError

        monkeypatch.setattr(_GOVERNANCE + ".add_member", _fail(ProjectAccessDeniedError("proj")))
        with pytest.raises(ToolError, match="Only an owner or project admin"):
            await manage_project(action="add_member", project_name="proj", user_id="newguy")

    async def test_unknown_project(self, monkeypatch):
        from memoryhub_core.exceptions import ProjectNotFoundError

        monkeypatch.setattr(_GOVERNANCE + ".add_member", _fail(ProjectNotFoundError("proj")))
        with pytest.raises(ToolError, match="not found"):
            await manage_project(action="add_member", project_name="proj", user_id="newguy")

    async def test_add_member_already_member(self, monkeypatch):
        monkeypatch.setattr(_GOVERNANCE + ".add_member", _fake_return(False))
        result = await manage_project(action="add_member", project_name="proj", user_id="existing")
        assert "already a member" in result["message"]


class TestRemoveMemberAction:
    @pytest.fixture(autouse=True)
    def db(self, monkeypatch):
        monkeypatch.setattr("src.tools.manage_project.get_db_session", _fake_db_session)
        monkeypatch.setattr("src.tools.manage_project.release_db_session", _fake_release)

    async def test_remove_member_success(self, monkeypatch):
        seen = {}

        async def fake_remove(session, actor, name, user_id):
            seen.update(actor=actor, args=(name, user_id))

        monkeypatch.setattr(_GOVERNANCE + ".remove_member", fake_remove)
        result = await manage_project(action="remove_member", project_name="proj", user_id="leaver")
        assert "leaver" in result["message"]
        assert seen["args"] == ("proj", "leaver") and seen["actor"].actor_id == "wjackson"

    async def test_remove_others_requires_admin_scope(self, monkeypatch):
        monkeypatch.setattr("src.tools.manage_project.get_claims_from_context", lambda: {
            "sub": "wjackson", "tenant_id": "default", "scopes": [],
        })
        monkeypatch.setattr(_GOVERNANCE + ".remove_member", _fail("governance must not be reached"))
        with pytest.raises(ToolError, match="memory:admin"):
            await manage_project(action="remove_member", project_name="proj", user_id="other")

    async def test_remove_self_allowed_without_admin_scope(self, monkeypatch):
        seen = {}

        async def fake_remove(session, actor, name, user_id):
            seen["actor"] = actor

        monkeypatch.setattr(_GOVERNANCE + ".remove_member", fake_remove)
        monkeypatch.setattr("src.tools.manage_project.get_claims_from_context", lambda: {
            "sub": "wjackson", "tenant_id": "default", "scopes": [],
        })
        result = await manage_project(action="remove_member", project_name="proj", user_id="wjackson")
        assert "wjackson" in result["message"]
        assert seen["actor"].administers is False

    async def test_remove_member_not_found(self, monkeypatch):
        from memoryhub_core.exceptions import MembershipNotFoundError

        monkeypatch.setattr(_GOVERNANCE + ".remove_member", _fail(MembershipNotFoundError("proj", "ghost")))
        with pytest.raises(ToolError, match="not a member"):
            await manage_project(action="remove_member", project_name="proj", user_id="ghost")

    async def test_remove_last_admin(self, monkeypatch):
        from memoryhub_core.exceptions import LastAdminError

        monkeypatch.setattr(_GOVERNANCE + ".remove_member", _fail(LastAdminError("proj")))
        with pytest.raises(ToolError, match="Cannot remove the last admin"):
            await manage_project(action="remove_member", project_name="proj", user_id="lastadmin")

    async def test_remove_last_owner(self, monkeypatch):
        from memoryhub_core.exceptions import LastOwnerError

        monkeypatch.setattr(_GOVERNANCE + ".remove_member", _fail(LastOwnerError("proj")))
        with pytest.raises(ToolError, match="last owner"):
            await manage_project(action="remove_member", project_name="proj", user_id="owner")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _FakeSession:
    """Minimal session stand-in that supports commit() and rollback()."""
    async def commit(self):
        pass

    async def rollback(self):
        pass

    async def execute(self, stmt):
        return _FakeResult()


class _FakeResult:
    def scalar_one_or_none(self):
        return None


async def _fake_db_session():
    return _FakeSession(), "gen"


async def _fake_release(gen):
    pass


def _fail(error):
    """Return an async function that raises ``error`` (an exception, or a message for AssertionError)."""
    async def _inner(*args, **kwargs):
        raise error if isinstance(error, Exception) else AssertionError(error)
    return _inner


def _fake_return(value):
    """Return an async function that returns the given value."""
    async def _inner(*args, **kwargs):
        return value
    return _inner
