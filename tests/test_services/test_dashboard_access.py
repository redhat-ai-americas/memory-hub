"""Role changes keep a durable audit intent before calling OpenShift."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from memoryhub_core.services.dashboard_access import SelfRoleChangeError, set_dashboard_role


@pytest.mark.asyncio
async def test_audit_intent_commits_before_external_role_change():
    db = MagicMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    gateway = MagicMock()
    gateway.set_direct_role = AsyncMock(return_value="user")
    calls = []

    async def committed():
        calls.append("audit")

    async def changed(*_args):
        calls.append("rbac")
        return "user"

    db.commit.side_effect = committed
    gateway.set_direct_role.side_effect = changed
    previous = await set_dashboard_role(
        db, gateway, tenant_id="tenant", actor="admin", username="alice", role="admin",
    )
    assert previous == "user"
    assert calls == ["audit", "rbac", "audit"]
    assert [call.args[0].event_type for call in db.add.call_args_list] == [
        "access.role_requested", "access.role_applied",
    ]


@pytest.mark.asyncio
async def test_failed_audit_prevents_rbac_change():
    db = MagicMock()
    db.commit = AsyncMock(side_effect=RuntimeError("audit unavailable"))
    db.rollback = AsyncMock()
    gateway = MagicMock()
    gateway.set_direct_role = AsyncMock()
    with pytest.raises(RuntimeError):
        await set_dashboard_role(
            db, gateway, tenant_id="tenant", actor="admin", username="alice", role="user",
        )
    gateway.set_direct_role.assert_not_awaited()
    db.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_admin_cannot_demote_themself():
    db = MagicMock()
    gateway = MagicMock()
    with pytest.raises(SelfRoleChangeError):
        await set_dashboard_role(
            db, gateway, tenant_id="tenant", actor="admin", username="admin", role=None,
        )
    db.add.assert_not_called()
