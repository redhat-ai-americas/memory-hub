from datetime import datetime

from pydantic import BaseModel, Field, model_validator


class CreateClientRequest(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def default_scopes_for_identity(cls, value):
        if isinstance(value, dict) and "default_scopes" not in value:
            return {**value, "default_scopes": [
                "memory:read:project" if value.get("identity_type") == "service" else "memory:read"
            ]}
        return value

    client_id: str = Field(min_length=1, max_length=255)
    client_name: str = Field(min_length=1, max_length=255)
    identity_type: str = Field(default="user", pattern="^(user|service)$")
    tenant_id: str = Field(min_length=1, max_length=255)
    default_scopes: list[str] = Field(default_factory=lambda: ["memory:read"])
    redirect_uris: list[str] | None = None
    public: bool = False
    # Internal admin API only: BFF derives this from its verified principal.
    # Auth persists the binding in the same transaction as the client.
    owner: str | None = Field(default=None, min_length=1, max_length=255)
    api_key_lifetime_days: int | None = Field(default=None, ge=1, le=3650)


class UpdateClientRequest(BaseModel):
    client_name: str | None = None
    active: bool | None = None
    default_scopes: list[str] | None = None
    redirect_uris: list[str] | None = None
    public: bool | None = None


class ClientResponse(BaseModel):
    client_id: str
    client_name: str
    identity_type: str
    tenant_id: str
    default_scopes: list[str]
    redirect_uris: list[str] | None = None
    public: bool
    active: bool
    created_at: datetime
    updated_at: datetime
    # The person the client belongs to (dashboard owner binding), if any.
    owner: str | None = None
    last_used_at: datetime | None = None
    api_key_expires_at: datetime | None = None


class CreateTrustedIssuerRequest(BaseModel):
    tenant_id: str = Field(min_length=1, max_length=255)
    issuer: str = Field(min_length=1, max_length=2048, pattern=r"^https://")
    audience: str = Field(min_length=1, max_length=255)
    jwks: dict
    actor_id: str = Field(min_length=1, max_length=255)


class VerifyTrustedIssuerRequest(BaseModel):
    tenant_id: str = Field(min_length=1, max_length=255)
    proof_token: str = Field(min_length=1)
    actor_id: str = Field(min_length=1, max_length=255)


class DisableTrustedIssuerRequest(BaseModel):
    tenant_id: str = Field(min_length=1, max_length=255)
    actor_id: str = Field(min_length=1, max_length=255)


class ClientCreatedResponse(ClientResponse):
    client_secret: str  # plaintext, shown once
    api_key: str | None = None  # plaintext, shown once when keys are enabled
    api_key_expires_at: datetime | None = None


class SecretRotatedResponse(BaseModel):
    client_id: str
    client_secret: str  # plaintext, shown once
    api_key: str | None = None  # also regenerated when keys are enabled
    api_key_expires_at: datetime | None = None


class ApiKeyRotatedResponse(BaseModel):
    client_id: str
    api_key: str
    api_key_expires_at: datetime | None = None


class ValidateApiKeyRequest(BaseModel):
    api_key: str


class ValidateApiKeyResponse(BaseModel):
    user_id: str
    name: str
    identity_type: str
    tenant_id: str
    scopes: list[str]


class CreateApiKeyRequest(BaseModel):
    label: str = Field(min_length=1, max_length=255)
    created_by: str = Field(min_length=1, max_length=255)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class RevokeApiKeyRequest(BaseModel):
    revoked_by: str = Field(min_length=1, max_length=255)


class ApiKeyResponse(BaseModel):
    id: str
    client_id: str
    prefix: str
    label: str
    created_by: str
    created_at: datetime
    expires_at: datetime | None = None
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
    revoked_by: str | None = None


class ApiKeyCreatedResponse(ApiKeyResponse):
    api_key: str  # plaintext, shown once


class ServiceKeyResponse(ApiKeyResponse):
    client_name: str
    client_active: bool


class ServiceKeysPage(BaseModel):
    items: list[ServiceKeyResponse]
    total: int
    limit: int
    offset: int


class VerifyApiKeyRequest(BaseModel):
    api_key: str = Field(min_length=1, max_length=255)
    tenant_id: str = Field(min_length=1, max_length=255)


class VerifyApiKeyResponse(BaseModel):
    client_id: str
    identity_type: str


class EndSessionsRequest(BaseModel):
    """Explicit end of a person's sessions (compromise, offboarding, block)."""

    tenant_id: str
    # Also revoke the refresh tokens of agents the person owns.
    include_agents: bool = False
    # Block the person: a disabled profile is refused by the dashboard, the
    # broker, refresh and every personal agent until re-enabled.
    disable: bool = False
    reason: str = Field(min_length=3, max_length=500)


class EndSessionsResponse(BaseModel):
    username: str
    sessions_revoked: int
    agent_tokens_revoked: int
    disabled: bool
    profile_found: bool
