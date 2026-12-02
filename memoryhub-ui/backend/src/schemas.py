"""Pydantic response models for the MemoryHub UI BFF API."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class GraphNode(BaseModel):
    id: str
    content: str
    stub: str
    scope: str
    weight: float
    branch_type: str | None
    owner_id: str | None
    version: int
    created_at: datetime
    updated_at: datetime
    metadata: dict | None = None
    parent_id: str | None = None


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    type: str  # "parent_child" | relationship_type value


class GraphResponse(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class ScopeCount(BaseModel):
    scope: str
    count: int


class RecentActivity(BaseModel):
    id: str
    stub: str
    scope: str
    owner_id: str | None  # None for admins: no individual activity (#667)
    updated_at: datetime
    action: str  # "created" or "updated"


class StatsResponse(BaseModel):
    total_memories: int
    scope_counts: list[ScopeCount]
    recent_activity: list[RecentActivity]
    mcp_health: bool


class MemoryDetail(BaseModel):
    id: str
    content: str
    stub: str
    scope: str
    weight: float
    branch_type: str | None
    owner_id: str | None
    version: int
    is_current: bool
    parent_id: str | None
    metadata: dict | None
    created_at: datetime
    updated_at: datetime
    expires_at: datetime | None
    children_count: int
    relationships: list[GraphEdge]


class VersionEntry(BaseModel):
    id: str
    version: int
    is_current: bool
    stub: str
    content: str
    created_at: datetime


class RuleVersionEntry(BaseModel):
    id: str
    version: int
    is_current: bool
    name: str
    edited_by: str | None
    created_at: datetime


class SearchMatch(BaseModel):
    id: str
    score: float


class CreateClientRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_id: str
    client_name: str
    identity_type: str = Field(default="user", pattern="^(user|service)$")
    tenant_id: str
    default_scopes: list[str] = Field(default_factory=lambda: ["memory:read"])


class UpdateClientRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_name: str | None = None
    active: bool | None = None
    default_scopes: list[str] | None = None


class ClientResponse(BaseModel):
    client_id: str
    client_name: str
    identity_type: str
    tenant_id: str
    default_scopes: list[str]
    active: bool | None
    created_at: datetime
    updated_at: datetime
    # True when this human is the bound owner (AgentOwner) of the client, which
    # is what credential rotation requires.
    owned: bool = False
    # Whether the client is bound to a person; the owner's name stays in the auth service.
    bound: bool | None = None
    # Last use and status only where the viewer may see the identity's
    # activity (Access.can_see_identity_activity): never a user agent's for an Admin.
    last_used_at: datetime | None = None
    status: str | None = None


class ClientCreatedResponse(ClientResponse):
    client_secret: str
    api_key: str | None = None
    api_key_expires_at: datetime | None = None


class SecretRotatedResponse(BaseModel):
    client_id: str
    client_secret: str
    api_key: str | None = None
    api_key_expires_at: datetime | None = None


class ApiKeyRotatedResponse(BaseModel):
    client_id: str
    api_key: str
    api_key_expires_at: datetime | None = None


class PublicConfigResponse(BaseModel):
    """Public-facing URLs used by the UI to generate contributor welcome text.

    These are the URLs an external agent would use to reach MemoryHub from
    outside the cluster. The BFF itself uses the internal SVC addresses.
    """

    mcp_url: str
    auth_url: str


class MeResponse(BaseModel):
    username: str
    # Durable MemoryHub id of the person (OpenShift RBAC mode); None otherwise.
    user_id: str | None = None
    name: str
    email: str | None
    initials: str
    source: str
    role: str
    tenant_id: str
    access: dict | None = None
    write: dict | None = None
    labs: bool = False
    capabilities: dict = Field(default_factory=dict)


class AuthStatusResponse(BaseModel):
    mode: str
    authenticated: bool
    api_key_login: bool
    local_accounts: bool
    user: str | None
    role: str
    cluster_domain: str | None
    setup_required: bool
    accounts_available: bool = False


class NavCountsResponse(BaseModel):
    memories: int
    review_queue: int


# --- Curation Rules ---

class CurationRuleResponse(BaseModel):
    id: str
    name: str
    description: str | None
    trigger: str
    tier: str
    config: dict
    action: str
    scope_filter: str | None
    layer: str
    owner_id: str | None
    override: bool
    enabled: bool
    priority: int
    version: int
    is_current: bool
    previous_version_id: str | None
    edited_by: str | None
    created_at: datetime
    updated_at: datetime


class CreateRuleRequest(BaseModel):
    name: str
    description: str | None = None
    trigger: str = "on_write"
    tier: str  # "regex" or "embedding"
    config: dict = {}
    action: str  # "block", "quarantine", "flag", etc.
    scope_filter: str | None = None
    layer: str = "user"
    owner_id: str | None = None
    override: bool = False
    enabled: bool = True
    priority: int = 100


class UpdateRuleRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    trigger: str | None = None
    tier: str | None = None
    config: dict | None = None
    action: str | None = None
    scope_filter: str | None = None
    layer: str | None = None
    owner_id: str | None = None
    override: bool | None = None
    enabled: bool | None = None
    priority: int | None = None
    edited_by: str | None = None


class TestRuleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tier: str
    sample: str = Field(max_length=10000)
    pattern: str | None = Field(default=None, max_length=512)
    pattern_set: str | None = None
    reference: str | None = None
    threshold: float | None = Field(default=None, ge=0.5, le=1)
    scope: str | None = None
    action: str


class RuleTestResult(BaseModel):
    matched: bool
    action: str
    matches: list[dict[str, str | None]]
    score: float | None = None
    threshold: float | None = None


# --- Contradiction Reports ---

class ContradictionResponse(BaseModel):
    id: str
    memory_id: str
    observed_behavior: str
    confidence: float
    reporter: str | None
    created_at: datetime
    resolved: bool
    resolved_at: datetime | None
    can_resolve: bool = False


class ContradictionStatsResponse(BaseModel):
    total: int
    unresolved: int
    high_confidence: int  # > 0.8
    medium_confidence: int  # 0.5 - 0.8
    low_confidence: int  # < 0.5


class UpdateContradictionRequest(BaseModel):
    resolved: bool
