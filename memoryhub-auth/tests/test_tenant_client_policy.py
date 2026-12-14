"""Policy enforcement at the credential issuer and verifier."""

import json
import os
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from src.models import TenantSettingsDocument

os.environ.setdefault("AUTH_ADMIN_KEY", "test-admin-key")
os.environ["AUTH_INTERNAL_SERVICE_KEY"] = "test-service-key"

ADMIN = {"X-Admin-Key": "test-admin-key"}
SERVICE = {"X-Service-Key": "test-service-key"}


@pytest.mark.asyncio
async def test_key_policy_is_enforced_at_issue_and_use(client, db_session, sample_client):
    db_session.add(TenantSettingsDocument(tenant_id="test-tenant", values={"quotas": {
        "connection_methods": "keys", "key_lifetime_days": 14, "key_lifetime_max_days": 30,
    }}))
    await db_session.commit()
    refused = await client.post("/admin/clients/test-agent/keys", headers=ADMIN,
                                json={"label": "Too long", "created_by": "alice", "expires_in_days": 31})
    assert refused.status_code == 422
    issued = await client.post("/admin/clients/test-agent/keys", headers=ADMIN,
                               json={"label": "CLI", "created_by": "alice"})
    assert issued.status_code == 201, issued.text
    expiry = datetime.fromisoformat(issued.json()["expires_at"])
    assert 13 < (expiry - datetime.now(UTC)).days + 1 <= 15
    assert (await client.post("/internal/validate-api-key", headers=SERVICE,
                              json={"api_key": issued.json()["api_key"]})).status_code == 200
    oauth = await client.post("/token", data={"grant_type": "client_credentials",
                                              "client_id": "test-agent", "client_secret": "test-secret-123"})
    assert oauth.status_code == 401

    policy = (await db_session.get(TenantSettingsDocument, "test-tenant"))
    policy.values = {"quotas": {"connection_methods": "oauth"}}
    await db_session.commit()
    assert (await client.post("/internal/validate-api-key", headers=SERVICE,
                              json={"api_key": issued.json()["api_key"]})).status_code == 401


@pytest.mark.asyncio
async def test_service_client_cannot_get_personal_or_unscoped_read(client):
    for scope in ("memory:read", "memory:read:user", "memory:write:user"):
        result = await client.post("/admin/clients", headers=ADMIN, json={
            "client_id": f"svc-{scope.replace(':', '-')}", "client_name": "Service",
            "identity_type": "service", "tenant_id": "test-tenant", "default_scopes": [scope],
        })
        assert result.status_code == 422


@pytest.mark.asyncio
async def test_trusted_issuer_requires_proof_and_tenant_match(client, sample_client):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    jwk.update({"kid": "signing-1", "alg": "RS256", "use": "sig"})
    added = await client.post("/admin/issuers", headers=ADMIN, json={
        "tenant_id": "test-tenant", "issuer": "https://external.example.com",
        "audience": "memoryhub-exchange", "jwks": {"keys": [jwk]}, "actor_id": "admin",
    })
    assert added.status_code == 201, added.text
    issuer_id = added.json()["id"]
    assert added.json()["active"] is False
    token = jwt.encode({"iss": "https://external.example.com", "aud": "memoryhub-exchange",
                        "sub": "system:serviceaccount:test-ns:my-agent",
                        "exp": datetime.now(UTC) + timedelta(minutes=5)}, private,
                       algorithm="RS256", headers={"kid": "signing-1"})
    bad = await client.post(f"/admin/issuers/{issuer_id}/verify", headers=ADMIN,
                            json={"tenant_id": "test-tenant", "proof_token": "bad", "actor_id": "admin"})
    assert bad.status_code == 422
    verified = await client.post(f"/admin/issuers/{issuer_id}/verify", headers=ADMIN,
                                 json={"tenant_id": "test-tenant", "proof_token": token, "actor_id": "admin"})
    assert verified.status_code == 200 and verified.json()["active"] is True
    with patch("src.routes.token.resolve_tenant", new_callable=AsyncMock, return_value="test-tenant"), \
         patch("src.routes.token.validate_subject_token", new_callable=AsyncMock) as k8s:
        result = await client.post("/token", data={
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "client_id": "test-agent", "subject_token": token,
        })
        assert result.status_code == 200, result.text
        k8s.assert_not_called()
    disabled = await client.post(f"/admin/issuers/{issuer_id}/disable", headers=ADMIN,
                                 json={"tenant_id": "test-tenant", "actor_id": "admin"})
    assert disabled.status_code == 200 and disabled.json()["active"] is False
