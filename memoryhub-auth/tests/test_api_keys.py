"""Stand-alone API keys, client last use and owner in client responses (migration 003)."""
import os
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select, update

os.environ.setdefault("AUTH_ADMIN_KEY", "test-admin-key")
os.environ["AUTH_INTERNAL_SERVICE_KEY"] = "test-service-key"

from src.models import AgentOwnerBinding, ApiKey, KeyAuditEvent, OAuthClient  # noqa: E402

from tests.conftest import TEST_CLIENT_SECRET  # noqa: E402

ADMIN = {"X-Admin-Key": "test-admin-key"}
SERVICE = {"X-Service-Key": "test-service-key"}
SCOPED = {"tenant_id": "test-tenant", "owner": "alice"}


@pytest.fixture
def _service_key(monkeypatch):
    monkeypatch.setenv("AUTH_INTERNAL_SERVICE_KEY", "test-service-key")
    monkeypatch.setenv("AUTH_ADMIN_KEY", "test-admin-key")


@pytest.fixture
async def owned_client(db_session, sample_client):
    db_session.add(AgentOwnerBinding(tenant_id="test-tenant", client_id="test-agent", owner="alice"))
    await db_session.commit()
    return sample_client


async def _issue(client, **body):
    payload = {"label": "CI runner", "created_by": "alice", **body}
    return await client.post("/admin/clients/test-agent/keys", params=SCOPED, json=payload, headers=ADMIN)


@pytest.mark.asyncio
@pytest.mark.usefixtures("_service_key")
class TestApiKeys:
    async def test_tenant_service_key_directory_filters_before_pagination(self, client, owned_client):
        service = await client.post("/admin/clients", json={
            "client_id": "service-one", "client_name": "Service one", "identity_type": "service",
            "tenant_id": "test-tenant", "owner": "alice",
        }, headers=ADMIN)
        assert service.status_code == 201, service.text
        other = await client.post("/admin/clients", json={
            "client_id": "service-other", "client_name": "Other service", "identity_type": "service",
            "tenant_id": "other-tenant", "owner": "alice",
        }, headers=ADMIN)
        assert other.status_code == 201, other.text
        for client_id, tenant in (("test-agent", "test-tenant"), ("service-other", "other-tenant"),
                                  ("service-one", "test-tenant"), ("service-one", "test-tenant")):
            issued = await client.post(f"/admin/clients/{client_id}/keys", params={"tenant_id": tenant},
                                       json={"label": "runner", "created_by": "alice"}, headers=ADMIN)
            assert issued.status_code == 201, issued.text
        params = {"tenant_id": "test-tenant", "limit": 1}
        first = (await client.get("/admin/service-keys", params=params, headers=ADMIN)).json()
        second = (await client.get("/admin/service-keys", params={**params, "offset": 1}, headers=ADMIN)).json()
        assert first["total"] == second["total"] == 2
        assert len(first["items"]) == len(second["items"]) == 1
        assert {first["items"][0]["id"], second["items"][0]["id"]} == {
            key["id"] for key in (await client.get("/admin/clients/service-one/keys",
                                                       params={"tenant_id": "test-tenant"}, headers=ADMIN)).json()
        }
        assert all(item["client_id"] == "service-one" for item in first["items"] + second["items"])
        assert all("api_key" not in item and "key_hash" not in item for item in first["items"])
        assert (await client.get("/admin/service-keys", params=params)).status_code == 401
        invalid = await client.get("/admin/service-keys", params={**params, "limit": 0}, headers=ADMIN)
        assert invalid.status_code == 422

    async def test_issue_list_use_and_revoke(self, client, owned_client, db_session):
        issued = await _issue(client, expires_in_days=30)
        assert issued.status_code == 201, issued.text
        body = issued.json()
        assert body["api_key"].startswith("mh-key-") and body["prefix"] == body["api_key"][:12]
        assert body["expires_at"] is not None and body["label"] == "CI runner"

        listed = (await client.get("/admin/clients/test-agent/keys", params=SCOPED, headers=ADMIN)).json()
        assert [k["id"] for k in listed] == [body["id"]]
        assert "api_key" not in listed[0] and "key_hash" not in listed[0]
        stored = (await db_session.execute(select(ApiKey))).scalar_one()
        assert body["api_key"] not in (stored.key_hash, stored.prefix)

        valid = await client.post("/internal/validate-api-key", json={"api_key": body["api_key"]}, headers=SERVICE)
        assert valid.status_code == 200 and valid.json()["user_id"] == "test-agent"
        db_session.expire_all()
        key = (await db_session.execute(select(ApiKey))).scalar_one()
        agent = (await db_session.execute(
            select(OAuthClient).where(OAuthClient.client_id == "test-agent"))).scalar_one()
        assert key.last_used_at is not None and agent.last_used_at is not None

        revoked = await client.post(f"/admin/clients/test-agent/keys/{body['id']}/revoke", params=SCOPED,
                                    json={"revoked_by": "alice"}, headers=ADMIN)
        assert revoked.json()["revoked_by"] == "alice" and revoked.json()["revoked_at"] is not None
        refused = await client.post("/internal/validate-api-key", json={"api_key": body["api_key"]}, headers=SERVICE)
        assert refused.status_code == 401
        events = (await db_session.execute(select(KeyAuditEvent).order_by(KeyAuditEvent.created_at))).scalars().all()
        assert [event.event_type for event in events] == ["identity.key_issued", "identity.key_revoked"]
        assert all(event.tenant_id == "test-tenant" and event.key_id == body["id"] for event in events)
        assert all(body["api_key"] not in repr(event.__dict__) for event in events)

    async def test_audit_failure_rolls_back_key_issue_and_revocation(self, client, owned_client, db_session):
        with patch("src.routes.admin._stage_key_audit", side_effect=RuntimeError("audit unavailable")), \
             pytest.raises(RuntimeError, match="audit unavailable"):
            await _issue(client, label="must roll back")
        assert (await db_session.execute(select(ApiKey))).scalars().all() == []
        assert (await db_session.execute(select(KeyAuditEvent))).scalars().all() == []

        issued = (await _issue(client)).json()
        with patch("src.routes.admin._stage_key_audit", side_effect=RuntimeError("audit unavailable")), \
             pytest.raises(RuntimeError, match="audit unavailable"):
            await client.post(f"/admin/clients/test-agent/keys/{issued['id']}/revoke", params=SCOPED,
                              json={"revoked_by": "alice"}, headers=ADMIN)
        db_session.expire_all()
        key = (await db_session.execute(select(ApiKey))).scalar_one()
        assert key.revoked_at is None
        events = (await db_session.execute(select(KeyAuditEvent))).scalars().all()
        assert [event.event_type for event in events] == ["identity.key_issued"]

    async def test_expired_keys_and_inactive_clients_are_refused(self, client, owned_client, db_session):
        expired = (await _issue(client)).json()
        await db_session.execute(update(ApiKey).where(ApiKey.id == expired["id"])
                                 .values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))
        await db_session.commit()
        assert (await client.post("/internal/validate-api-key", json={"api_key": expired["api_key"]},
                                  headers=SERVICE)).status_code == 401
        live = (await _issue(client, label="Laptop")).json()
        await db_session.execute(update(OAuthClient).where(OAuthClient.client_id == "test-agent").values(active=False))
        await db_session.commit()
        assert (await client.post("/internal/validate-api-key", json={"api_key": live["api_key"]},
                                  headers=SERVICE)).status_code == 401

    async def test_keys_follow_the_tenant_and_owner_filters(self, client, owned_client):
        key = (await _issue(client)).json()
        for params in ({"tenant_id": "other-tenant"}, {"tenant_id": "test-tenant", "owner": "bob"}):
            assert (await client.get("/admin/clients/test-agent/keys", params=params,
                                     headers=ADMIN)).status_code == 404
            assert (await client.post("/admin/clients/test-agent/keys", params=params, headers=ADMIN,
                                      json={"label": "x", "created_by": "bob"})).status_code == 404
            assert (await client.post(f"/admin/clients/test-agent/keys/{key['id']}/revoke", params=params,
                                      headers=ADMIN, json={"revoked_by": "bob"})).status_code == 404
        assert (await client.get("/admin/clients/test-agent/keys", params=SCOPED)).status_code == 401

    async def test_unknown_key_and_bad_input(self, client, owned_client):
        assert (await client.post("/admin/clients/test-agent/keys/no-such-key/revoke", params=SCOPED,
                                  headers=ADMIN, json={"revoked_by": "alice"})).status_code == 404
        assert (await _issue(client, expires_in_days=400)).status_code == 422
        assert (await _issue(client, label="")).status_code == 422


@pytest.mark.asyncio
@pytest.mark.usefixtures("_service_key")
class TestClientUsageAndOwner:
    async def test_token_issue_records_last_use_and_responses_carry_the_owner(self, client, owned_client):
        before = (await client.get("/admin/clients/test-agent", params={"tenant_id": "test-tenant"},
                                   headers=ADMIN)).json()
        assert (before["owner"], before["last_used_at"]) == ("alice", None)
        token = await client.post("/token", data={"grant_type": "client_credentials", "client_id": "test-agent",
                                                  "client_secret": TEST_CLIENT_SECRET})
        assert token.status_code == 200
        listed = (await client.get("/admin/clients", params={"tenant_id": "test-tenant"}, headers=ADMIN)).json()
        agent = next(c for c in listed if c["client_id"] == "test-agent")
        assert agent["owner"] == "alice" and agent["last_used_at"] is not None

    async def test_a_failed_grant_records_no_use(self, client, owned_client):
        await client.post("/token", data={"grant_type": "client_credentials", "client_id": "test-agent",
                                          "client_secret": "wrong"})
        agent = (await client.get("/admin/clients/test-agent", params={"tenant_id": "test-tenant"},
                                  headers=ADMIN)).json()
        assert agent["last_used_at"] is None


@pytest.mark.asyncio
@pytest.mark.usefixtures("_service_key")
class TestVerifyApiKey:
    async def test_a_key_proves_which_client_it_belongs_to_in_the_tenant(self, client, owned_client):
        key = (await _issue(client)).json()["api_key"]
        found = await client.post("/admin/verify-api-key", json={"api_key": key, "tenant_id": "test-tenant"},
                                  headers=ADMIN)
        assert found.json() == {"client_id": "test-agent", "identity_type": "user"}
        wrong = ({"api_key": key, "tenant_id": "other-tenant"}, {"api_key": "mh-key-wrong", "tenant_id": "test-tenant"})
        for body in wrong:
            assert (await client.post("/admin/verify-api-key", json=body, headers=ADMIN)).status_code == 404
        assert (await client.post("/admin/verify-api-key", json={"api_key": key, "tenant_id": "test-tenant"})
                ).status_code == 401
