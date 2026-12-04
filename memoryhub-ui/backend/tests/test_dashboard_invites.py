"""Invitation lifecycle and RBAC grant semantics without a live cluster."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from memoryhub_core.models.dashboard_invite import DashboardInvite
from memoryhub_core.models.human_identity import HumanIdentity
from memoryhub_core.services import dashboard_invites
from memoryhub_core.services.human_identity import HumanIdentityRefusedError, check_profile_claim
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import src.accounts_adapter as adapter
from src.access_grants import GrantConflictError, KubeRoleGrantGateway, binding_name
from src.authorization import Principal, get_principal
from src.config import Settings, get_settings
from src.identity import Authentication, VerifiedIdentity
from src.main import app

pytest_plugins = ("tests.test_admin_privacy_pg",)


@pytest.mark.asyncio
async def test_invitation_is_tenant_scoped_single_use_and_addressed_to_sso_username(monkeypatch):
    events = []
    monkeypatch.setattr(dashboard_invites, "stage_event", lambda _db, **kw: events.append(kw["event_type"]))
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(DashboardInvite.__table__.create)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            invite, code = await dashboard_invites.create(db, tenant_id="tenant-a", actor="admin",
                                                           target_username="alice")
            await db.commit()
            assert code not in repr(invite) and invite.token_hash != code
            with pytest.raises(dashboard_invites.InviteUnavailableError):
                await dashboard_invites.claim(db, tenant_id="tenant-b", username="alice", token=code)
            with pytest.raises(dashboard_invites.InviteUnavailableError):
                await dashboard_invites.claim(db, tenant_id="tenant-a", username="bob", token=code)
            claimed = await dashboard_invites.claim(db, tenant_id="tenant-a", username="alice", token=code)
            claimed_at = claimed.claimed_at
            await db.commit()
            with pytest.raises(dashboard_invites.InviteBusyError):
                await dashboard_invites.claim(db, tenant_id="tenant-a", username="alice", token=code)
            await dashboard_invites.finish(db, tenant_id="tenant-a", username="alice",
                                           invite_id=invite.id, claimed_at=claimed_at, granted=True)
            await db.commit()
            with pytest.raises(dashboard_invites.InviteUnavailableError):
                await dashboard_invites.claim(db, tenant_id="tenant-a", username="alice", token=code)
            assert events == ["access.invitation_created", "access.invitation_claimed", "access.invitation_accepted"]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_expired_and_revoked_invitations_cannot_be_claimed(monkeypatch):
    monkeypatch.setattr(dashboard_invites, "stage_event", lambda *_args, **_kw: None)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(DashboardInvite.__table__.create)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            expired, expired_code = await dashboard_invites.create(db, tenant_id="t", actor="admin",
                                                                   target_username="alice")
            expired.expires_at = datetime.now(UTC) - timedelta(days=1)
            revoked, revoked_code = await dashboard_invites.create(db, tenant_id="t", actor="admin",
                                                                   target_username="bob")
            await db.commit()
            await dashboard_invites.revoke(db, tenant_id="t", actor="admin", invite_id=revoked.id)
            await db.commit()
            for username, code in (("alice", expired_code), ("bob", revoked_code)):
                with pytest.raises(dashboard_invites.InviteUnavailableError):
                    await dashboard_invites.claim(db, tenant_id="t", username=username, token=code)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_invitation_rejects_a_username_that_cannot_match_sso(monkeypatch):
    monkeypatch.setattr(dashboard_invites, "stage_event", lambda *_args, **_kw: None)
    for username in (" ", " alice", "alice ", "alice\tadmin", "alice/admin"):
        with pytest.raises(ValueError, match="Invalid SSO username"):
            await dashboard_invites.create(MagicMock(), tenant_id="t", actor="admin",
                                           target_username=username)


def test_invitation_projection_never_exposes_the_code_or_creator():
    row = SimpleNamespace(id=uuid4(), target_username="alice", created_by="admin",
                          token_hash="secret-hash", created_at=datetime.now(UTC),
                          expires_at=datetime.now(UTC) + timedelta(days=7),
                          state="open", accepted_at=None)
    view = adapter._invitation_view(row)
    assert view["username"] == "alice"
    assert "created_by" not in view and "token_hash" not in view and "code" not in view


@pytest.mark.asyncio
async def test_invitation_grant_never_demotes_admin_and_is_retryable():
    username = "alice"
    admin_binding = {
        "metadata": {"name": binding_name(username, "admin"),
                     "labels": {"memoryhub.io/managed-by": "dashboard"}},
        "subjects": [{"kind": "User", "name": username}],
        "roleRef": {"name": "memoryhub-dashboard-admin"},
    }
    kube = SimpleNamespace(role_bindings=AsyncMock(return_value=[admin_binding]),
                           create_role_binding=AsyncMock())
    gateway = KubeRoleGrantGateway(kube, "dashboard")
    await gateway.ensure_invited_user(username, "inviter")
    created = kube.create_role_binding.await_args.args[1]
    assert created["roleRef"]["name"] == "memoryhub-dashboard-user"
    assert created["metadata"]["name"] == binding_name(username, "user")
    kube.role_bindings.return_value = [admin_binding, created]
    await gateway.ensure_invited_user(username, "inviter")
    kube.create_role_binding.assert_awaited_once()
    invalid = {**created, "roleRef": {"name": "memoryhub-dashboard-admin"}}
    kube.role_bindings.return_value = [invalid]
    with pytest.raises(GrantConflictError):
        await gateway.ensure_invited_user(username, "inviter")


@pytest.mark.asyncio
async def test_existing_username_cannot_be_claimed_by_another_sso_subject():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(HumanIdentity.__table__.create)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            db.add(HumanIdentity(id=str(uuid4()), tenant_id="tenant-a", issuer="openshift",
                                 subject="original-uid", username="alice"))
            await db.commit()
            with pytest.raises(HumanIdentityRefusedError, match="different account"):
                await check_profile_claim(db, "tenant-a", issuer="openshift",
                                          subject="reused-uid", username="alice")
            assert await check_profile_claim(db, "tenant-a", issuer="openshift",
                                             subject="original-uid", username="alice") is not None
    finally:
        await engine.dispose()


def test_only_invitation_acceptance_is_open_to_sso_users_without_dashboard_rbac():
    """The proxy authenticates everyone; protected API routes need BFF RBAC."""
    from fastapi.routing import APIRoute

    public = set()
    for wrapper in app.routes:
        routes = getattr(getattr(wrapper, "original_router", None), "routes", [wrapper])
        for route in routes:
            if not isinstance(route, APIRoute) or not route.path.startswith("/api/"):
                continue
            dependencies = set()

            def collect(dependant):
                for child in dependant.dependencies:
                    if child.call:
                        dependencies.add(child.call.__name__)
                    collect(child)

            collect(route.dependant)
            if not {"get_principal", "get_access"} & dependencies:
                public.add((next(iter(route.methods)), route.path))
    assert public == {("GET", "/api/public-config"), ("POST", "/api/invitations/accept")}
    proxy_manifest = Path(__file__).resolve().parents[2] / "openshift.yaml"
    assert "--openshift-sar" not in proxy_manifest.read_text()


@pytest.mark.asyncio
async def test_acceptance_authenticates_sso_without_an_existing_dashboard_role(monkeypatch):
    authn = Authentication(VerifiedIdentity("alice", "openshift", "uid-alice"), credential="sso-token")
    identity = SimpleNamespace(authenticate=AsyncMock(return_value=authn))
    gateway = SimpleNamespace(ensure_invited_user=AsyncMock())
    resolver = SimpleNamespace(invalidate=MagicMock())
    invite = SimpleNamespace(id=uuid4(), created_by="admin", claimed_at=datetime.now(UTC))
    claim = AsyncMock(return_value=invite)
    finish = AsyncMock()
    monkeypatch.setattr(adapter, "identity_provider_for", lambda _settings: identity)
    monkeypatch.setattr(adapter, "rbac_adapter_for", lambda _settings: resolver)
    monkeypatch.setattr(adapter, "KubeRoleGrantGateway", lambda *_args: gateway)
    monkeypatch.setattr(adapter, "kube_client_for", lambda _settings: object())
    monkeypatch.setattr(adapter.invite_service, "claim", claim)
    monkeypatch.setattr(adapter.invite_service, "finish", finish)
    monkeypatch.setattr(adapter, "check_profile_claim", AsyncMock(return_value=None))
    settings = SimpleNamespace(ui_role_source="openshift-rbac", ui_tenant_id="t",
                               identity_problem=lambda: None, rbac_namespace=lambda: "dashboard")
    db = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())
    result = await adapter.accept_invitation(adapter.AcceptInvitation(code="x" * 40), MagicMock(), settings, db)
    assert result == {"accepted": True, "role": "user"}
    claim.assert_awaited_once_with(db, tenant_id="t", username="alice", token="x" * 40)
    gateway.ensure_invited_user.assert_awaited_once_with("alice", "admin")
    finish.assert_awaited_once_with(db, tenant_id="t", username="alice", invite_id=invite.id,
                                    claimed_at=invite.claimed_at, granted=True)
    resolver.invalidate.assert_called_once_with(authn.credential_digest)


async def test_sso_invitation_round_trip_and_replay_is_denied(env, monkeypatch):
    http = env["http"]
    async with env["sessions"]() as db:
        await db.execute(delete(DashboardInvite).where(DashboardInvite.tenant_id == "tenant-privacy"))
        await db.commit()
    settings = Settings(ui_role_source="openshift-rbac", ui_tenant_id="tenant-privacy",
                        ui_rbac_namespace="dashboard")
    previous_settings = app.dependency_overrides.get(get_settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_principal] = lambda: Principal("admin", "admin", "tenant-privacy")
    identity = SimpleNamespace(authenticate=AsyncMock(return_value=Authentication(
        VerifiedIdentity("alice", "openshift", "uid-alice"), credential="sso-token")))
    gateway = SimpleNamespace(ensure_invited_user=AsyncMock())
    resolver = SimpleNamespace(invalidate=MagicMock())
    monkeypatch.setattr(adapter, "identity_provider_for", lambda _settings: identity)
    monkeypatch.setattr(adapter, "KubeRoleGrantGateway", lambda *_args: gateway)
    monkeypatch.setattr(adapter, "kube_client_for", lambda _settings: object())
    monkeypatch.setattr(adapter, "rbac_adapter_for", lambda _settings: resolver)
    try:
        created = await http.post("/api/accounts/invites", json={"username": "alice"})
        assert created.status_code == 201, created.text
        code = created.json()["code"]
        listing = (await http.get("/api/accounts/invites")).json()
        assert len(listing["items"]) == 1
        assert "code" not in listing["items"][0]
        assert "created_by" not in listing["items"][0]
        accepted = await http.post("/api/invitations/accept", json={"code": code})
        assert accepted.status_code == 200, accepted.text
        assert accepted.json() == {"accepted": True, "role": "user"}
        gateway.ensure_invited_user.assert_awaited_once_with("alice", "admin")
        replay = await http.post("/api/invitations/accept", json={"code": code})
        assert replay.status_code == 404
        assert (await http.get("/api/accounts/invites")).json()["items"][0]["state"] == "accepted"
    finally:
        app.dependency_overrides.pop(get_principal, None)
        if previous_settings is None:
            app.dependency_overrides.pop(get_settings, None)
        else:
            app.dependency_overrides[get_settings] = previous_settings
        async with env["sessions"]() as db:
            await db.execute(delete(DashboardInvite).where(DashboardInvite.tenant_id == "tenant-privacy"))
            await db.commit()
