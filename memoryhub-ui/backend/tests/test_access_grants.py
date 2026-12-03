"""Named dashboard grants never rewrite operator-managed RoleBindings."""

from unittest.mock import AsyncMock

import pytest

from src.access_grants import GrantConflictError, KubeRoleGrantGateway, binding_name


def binding(username: str, role: str, *, managed: bool = True) -> dict:
    return {
        "metadata": {
            "name": binding_name(username, role) if managed else "operator-binding",
            "labels": {"memoryhub.io/managed-by": "dashboard"} if managed else {},
        },
        "roleRef": {"kind": "Role", "name": f"memoryhub-dashboard-{role}"},
        "subjects": [{"kind": "User", "name": username}],
    }


@pytest.mark.asyncio
async def test_grant_creates_only_a_named_user_binding():
    client = AsyncMock()
    client.role_bindings.return_value = []
    gateway = KubeRoleGrantGateway(client, "ui")
    assert await gateway.set_direct_role("alice", "user", "admin") is None
    body = client.create_role_binding.await_args.args[1]
    assert body["subjects"] == [{
        "kind": "User", "name": "alice", "apiGroup": "rbac.authorization.k8s.io",
    }]
    assert body["roleRef"]["name"] == "memoryhub-dashboard-user"
    client.delete_role_binding.assert_not_awaited()


@pytest.mark.asyncio
async def test_role_change_creates_new_binding_before_removing_old_one():
    client = AsyncMock()
    client.role_bindings.return_value = [binding("alice", "user")]
    events = []

    async def created(*_args):
        events.append("create")

    async def deleted(*_args):
        events.append("delete")

    client.create_role_binding.side_effect = created
    client.delete_role_binding.side_effect = deleted
    gateway = KubeRoleGrantGateway(client, "ui")
    assert await gateway.set_direct_role("alice", "admin", "admin") == "user"
    assert events == ["create", "delete"]


@pytest.mark.asyncio
async def test_external_direct_binding_cannot_be_replaced():
    client = AsyncMock()
    client.role_bindings.return_value = [binding("alice", "admin", managed=False)]
    with pytest.raises(GrantConflictError):
        await KubeRoleGrantGateway(client, "ui").set_direct_role("alice", "user", "admin")
    client.create_role_binding.assert_not_awaited()
    client.delete_role_binding.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_old_binding_removal_compensates_new_grant():
    client = AsyncMock()
    client.role_bindings.return_value = [binding("alice", "user")]
    names = []

    async def deleted(_namespace, name):
        names.append(name)
        if name == binding_name("alice", "user"):
            raise RuntimeError("Kubernetes unavailable")

    client.delete_role_binding.side_effect = deleted
    with pytest.raises(RuntimeError):
        await KubeRoleGrantGateway(client, "ui").set_direct_role("alice", "admin", "admin")
    assert names == [binding_name("alice", "user"), binding_name("alice", "admin")]


@pytest.mark.asyncio
async def test_failed_compensation_is_logged_for_reconciliation(caplog):
    client = AsyncMock()
    client.role_bindings.return_value = [binding("alice", "user")]
    client.delete_role_binding.side_effect = RuntimeError("Kubernetes unavailable")
    with pytest.raises(RuntimeError, match="Kubernetes unavailable"):
        await KubeRoleGrantGateway(client, "ui").set_direct_role("alice", "admin", "admin")
    assert "Failed to compensate dashboard grant for alice (admin)" in caplog.text
    assert client.delete_role_binding.await_count == 2
