"""Accounts API keeps person activity private and checks the admin boundary."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

import src.accounts_adapter as adapter
from src.authorization import Principal, get_principal
from src.config import Settings, get_settings
from src.database import get_db
from src.main import app


@pytest.fixture(autouse=True)
def clean_overrides():
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def configure(role: str, settings: Settings) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal("admin", role, "tenant-a")
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = lambda: None


@pytest.mark.asyncio
async def test_admin_sees_direct_grants_without_person_activity(monkeypatch):
    settings = Settings(ui_role_source="openshift-rbac", ui_rbac_namespace="ui")
    configure("admin", settings)
    monkeypatch.setattr(adapter, "tenant_profiles", AsyncMock(return_value=[
        SimpleNamespace(id="id-1", username="alice", display_name=None, disabled_at=None),
    ]))
    kube = AsyncMock()
    kube.role_bindings.return_value = [{
        "metadata": {"name": "direct-user", "labels": {"memoryhub.io/managed-by": "dashboard"}},
        "roleRef": {"kind": "Role", "name": "memoryhub-dashboard-user"},
        "subjects": [{"kind": "User", "name": "alice"}],
    }]
    monkeypatch.setattr(adapter, "kube_client_for", lambda _settings: kube)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        response = await http.get("/api/accounts")
    assert response.status_code == 200
    assert response.json()["items"] == [{
        "id": "id-1", "username": "alice", "role": "user", "status": "active",
        "role_source": "direct", "display_name": None, "last_sign_in": None,
    }]
    kube.role_bindings.assert_awaited_once_with("ui")


@pytest.mark.asyncio
async def test_non_admin_cannot_list_or_change_accounts(monkeypatch):
    configure("user", Settings(ui_role_source="lists", ui_admin_users="admin"))
    query = AsyncMock()
    monkeypatch.setattr(adapter, "tenant_profiles", query)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        listing = await http.get("/api/accounts")
        update = await http.patch("/api/accounts/id-1", json={"status": "disabled"})
    assert listing.status_code == update.status_code == 403
    query.assert_not_awaited()


@pytest.mark.asyncio
async def test_lists_mode_refuses_direct_role_mutation():
    configure("admin", Settings(ui_role_source="lists", ui_admin_users="admin"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        response = await http.put("/api/accounts/grants/alice", json={"role": "user"})
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_account_policy_keeps_personal_content_private():
    configure("admin", Settings(ui_role_source="openshift-rbac"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        response = await http.get("/api/accounts/policy")
    assert response.status_code == 200
    assert response.json() == {
        "signup_mode": "rbac",
        "admin_personal_content": "never",
        "group_membership_managed_by": "openshift",
    }
