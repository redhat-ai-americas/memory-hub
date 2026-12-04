"""Trusted issuer routes keep the tenant and actor in the verified principal."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from memoryhub_core.authorization.human import Access, Principal

from src import identities_adapter


@pytest.mark.asyncio
async def test_issuer_mutations_use_verified_tenant_and_actor():
    admin = Access(principal=Principal("alice", "admin", "tenant-a"))
    response = MagicMock()
    response.json.return_value = {"id": "issuer-1", "active": False}
    with patch.object(identities_adapter.auth_proxy, "_admin_request",
                      new=AsyncMock(return_value=response)) as request:
        await identities_adapter.issuer_create(
            identities_adapter.NewIssuerBody(issuer="https://id.example.com",
                                             audience="memoryhub", jwks={"keys": []}),
            MagicMock(), admin,
        )
        assert request.await_args.kwargs["json_body"]["tenant_id"] == "tenant-a"
        assert request.await_args.kwargs["json_body"]["actor_id"] == "alice"
        await identities_adapter.issuer_disable("issuer-1", MagicMock(), admin)
        assert request.await_args.kwargs["json_body"]["tenant_id"] == "tenant-a"


@pytest.mark.asyncio
async def test_user_cannot_access_issuer_administration():
    user = Access(principal=Principal("bob", "user", "tenant-a"))
    with pytest.raises(HTTPException) as error:
        await identities_adapter.issuer_list(MagicMock(), user)
    assert error.value.status_code == 403
