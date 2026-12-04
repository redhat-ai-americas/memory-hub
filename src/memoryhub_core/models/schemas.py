"""Pydantic v2 schemas for memory node API data.

These models handle validation, serialization, and documentation for the
REST API layer. They are intentionally separate from the SQLAlchemy ORM models.
"""

import uuid
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RelationshipType(StrEnum):
    """Controlled vocabulary for graph edge types between memory nodes."""

    derived_from = "derived_from"
    supersedes = "supersedes"
    conflicts_with = "conflicts_with"
    related_to = "related_to"
    mentions = "mentions"  # Phase 2: memory -> entity (system-managed)
    precedes = "precedes"  # procedural step ordering (#552)
    requires = "requires"  # procedural precondition (#552)
    alternative_to = "alternative_to"  # procedural branching path (#552)


class MemoryScope(StrEnum):
    """Scope hierarchy from personal to enterprise-wide."""

    USER = "user"
    PROJECT = "project"
    CAMPAIGN = "campaign"
    ROLE = "role"
    ORGANIZATIONAL = "organizational"
    ENTERPRISE = "enterprise"
    ENTITY = "entity"  # Phase 2: auto-extracted entity nodes


class ContentType(StrEnum):
    """Content classification for memory nodes (#237, #552)."""

    EXPERIENTIAL = "experiential"
    KNOWLEDGE = "knowledge"
    BEHAVIORAL = "behavioral"
    PROCEDURAL = "procedural"



class UpstreamTrustLevel(StrEnum):
    """Trust level of upstream content that produced this memory (#559)."""

    TRUSTED = "trusted"
    UNTRUSTED = "untrusted"
    MIXED = "mixed"


class CampaignStatus(StrEnum):
    """Lifecycle states for a campaign."""

    ACTIVE = "active"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class StorageType(StrEnum):
    """Where the memory content is physically stored."""

    INLINE = "inline"
    S3 = "s3"


# -- Input schemas --


class MemoryNodeCreate(BaseModel):
    """Input schema for creating a new memory node."""

    content: str = Field(min_length=1, description="The memory content text")
    scope: MemoryScope
    weight: float = Field(default=0.7, ge=0.0, le=1.0, description="Injection priority (0.0-1.0)")
    owner_id: str = Field(min_length=1, description="Owning user, project, or org identifier")
    actor_id: str | None = Field(default=None, description="Authenticated principal who performed the operation")
    driver_id: str | None = Field(
        default=None, description="Upstream user or agent on whose behalf the action was taken"
    )
    scope_id: str | None = Field(default=None, description="Project ID or role name for project/role-scoped memories")
    parent_id: uuid.UUID | None = Field(default=None, description="Parent node for branch creation")
    branch_type: str | None = Field(
        default=None,
        description="Branch type (rationale, provenance, description, etc.). Null for root memories.",
    )
    metadata: dict[str, Any] | None = Field(default=None, description="Extensible metadata")
    domains: list[str] | None = Field(
        default=None, description="Crosscutting knowledge domain tags (e.g., 'React', 'Spring Boot')"
    )
    content_type: ContentType = Field(default=ContentType.EXPERIENTIAL, description="Memory classification type")
    source: str | None = Field(default=None, description="Memory source: agent, dreaming, import")
    upstream_trust_level: UpstreamTrustLevel = Field(
        default=UpstreamTrustLevel.TRUSTED,
        description="Trust level of upstream content: trusted, untrusted, or mixed",
    )
    relevant_until: datetime | None = Field(
        default=None,
        description="Semantic expiry timestamp. NULL means evergreen or version-bound.",
    )
    chunk_target_tokens: int | None = Field(
        default=None,
        description="Target tokens per chunk. None uses the server default (256).",
    )
    chunk_overlap_tokens: int | None = Field(
        default=None,
        description="Overlap tokens between consecutive chunks. None uses the server default (0).",
    )


class MemoryNodeUpdate(BaseModel):
    """Input schema for updating an existing memory node.

    All fields are optional; only provided fields are applied.
    """

    content: str | None = Field(default=None, min_length=1)
    weight: float | None = Field(default=None, ge=0.0, le=1.0)
    metadata: dict[str, Any] | None = None
    domains: list[str] | None = Field(default=None, description="Updated domain tags")
    content_type: ContentType | None = None
    source: str | None = None


# -- Output schemas --


class MemoryNodeRead(BaseModel):
    """Full output schema for reading a memory node.

    Note: has_children and has_rationale are not ORM attributes — they must be
    populated explicitly by the service layer via query results.
    """

    model_config = {"from_attributes": True, "populate_by_name": True}

    id: uuid.UUID
    logical_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None
    content: str
    stub: str
    storage_type: StorageType
    content_ref: str | None
    weight: float
    scope: MemoryScope
    branch_type: str | None
    owner_id: str
    actor_id: str | None = None
    driver_id: str | None = None
    # Required field. Phase 3 (#46) wires tenant_id through every
    # service-layer write path, so every MemoryNodeRead constructed from an
    # ORM row now carries the real tenant. A missing tenant_id here is a
    # bug in the service layer and must fail loudly at validation time.
    tenant_id: str
    scope_id: str | None = None
    domains: list[str] | None = None
    content_type: ContentType = ContentType.EXPERIENTIAL
    source: str = Field(default="agent", description="What produced this memory")
    upstream_trust_level: str = Field(default="trusted", description="Trust level of upstream content")
    content_hash: str | None = None
    is_current: bool
    version: int
    previous_version_id: uuid.UUID | None
    metadata: dict[str, Any] | None = Field(default=None, validation_alias="metadata_")
    created_at: datetime
    updated_at: datetime
    expires_at: datetime | None = None
    relevant_until: datetime | None = None
    temporal_status: str | None = None  # computed by service layer
    has_children: bool = False  # populated by service layer, not from ORM
    has_rationale: bool = False  # populated by service layer, not from ORM
    branch_count: int = 0  # populated by service layer via COUNT(*) over children
    # When this node is not the current version of its memory, points at the
    # current version so callers can pivot in one round-trip. None when this
    # node is itself current.
    current_version_id: uuid.UUID | None = None
    relationships: list["RelationshipRead"] | None = None  # populated when requested
    content_truncated: bool = False
    full_available: bool = False


class MemoryNodeStub(BaseModel):
    """Lightweight output for stub injection into agent context."""

    model_config = {"from_attributes": True}

    id: uuid.UUID
    parent_id: uuid.UUID | None = None
    stub: str
    scope: MemoryScope
    weight: float
    branch_type: str | None = None
    has_children: bool = False
    has_rationale: bool = False
    domains: list[str] | None = None
    content_type: ContentType | None = None
    source: str = Field(default="agent", description="What produced this memory")
    upstream_trust_level: str = Field(default="trusted", description="Trust level of upstream content")
    created_at: datetime | None = None  # needed for cache-optimized sort ordering (#175)
    content_truncated: bool = True
    full_available: bool = True


class RelationshipCreate(BaseModel):
    """Input schema for creating a directed edge between two memory nodes."""

    source_id: uuid.UUID
    target_id: uuid.UUID
    relationship_type: RelationshipType
    created_by: str = Field(min_length=1)
    metadata: dict[str, Any] | None = None

    @field_validator("target_id")
    @classmethod
    def target_not_source(cls, v: uuid.UUID, info: Any) -> uuid.UUID:
        if info.data.get("source_id") == v:
            raise ValueError("source_id and target_id must be different")
        return v


class RelationshipRead(BaseModel):
    """Output schema for a graph relationship edge."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    source_id: uuid.UUID
    target_id: uuid.UUID
    relationship_type: RelationshipType
    metadata: dict[str, Any] | None = Field(default=None, validation_alias="metadata_")
    created_at: datetime
    created_by: str
    # Required field — populated by the service layer from the ORM row.
    # Relationships inherit tenant from their source memory; see Phase 3 of #46.
    tenant_id: str
    # Temporal validity (#170). valid_from is when the relationship became
    # semantically valid; valid_until is NULL for active edges.
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    # Optionally populated by the service layer from the linked node stubs
    source_stub: str | None = None
    target_stub: str | None = None


class MemoryVersionInfo(BaseModel):
    """Version chain entry for a memory node."""

    model_config = {"from_attributes": True}

    id: uuid.UUID
    logical_id: uuid.UUID | None = None
    version: int = Field(ge=1)
    is_current: bool
    created_at: datetime
    stub: str
    content: str = ""
    expires_at: datetime | None = None
    # Who wrote this version and with what weight, as on the memory itself.
    weight: float | None = None
    actor_id: str | None = None
    driver_id: str | None = None


# -- Curation schemas --


class RuleTrigger(StrEnum):
    """When the curation engine evaluates a rule."""

    ON_WRITE = "on_write"
    ON_READ = "on_read"
    PERIODIC = "periodic"
    ON_CONTRADICTION_COUNT = "on_contradiction_count"


class RuleTier(StrEnum):
    """Evaluation strategy for a rule."""

    REGEX = "regex"
    EMBEDDING = "embedding"


class RuleAction(StrEnum):
    """What the engine does when a rule matches."""

    BLOCK = "block"
    QUARANTINE = "quarantine"
    FLAG = "flag"
    REJECT_WITH_POINTER = "reject_with_pointer"
    MERGE = "merge"
    DECAY_WEIGHT = "decay_weight"


class RuleLayer(StrEnum):
    """Ownership layer; determines who can define rules and precedence."""

    SYSTEM = "system"
    ORGANIZATIONAL = "organizational"
    USER = "user"


class CuratorRuleCreate(BaseModel):
    """Input schema for creating a new curation rule."""

    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    trigger: RuleTrigger
    tier: RuleTier
    config: dict[str, Any] = Field(default_factory=dict)
    action: RuleAction
    scope_filter: str | None = Field(
        default=None,
        description="MemoryScope value to restrict this rule; null means all scopes.",
    )
    layer: RuleLayer
    owner_id: str | None = Field(
        default=None,
        description="Required for user-layer rules; null for system/organizational.",
    )
    override: bool = Field(
        default=False,
        description="When true, this rule can override rules from a higher layer.",
    )
    enabled: bool = True
    priority: int = Field(ge=0, description="Lower number = higher priority (evaluated first).")


class CuratorRuleRead(BaseModel):
    """Output schema for reading a curation rule."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    name: str
    description: str | None = None
    trigger: RuleTrigger
    tier: RuleTier
    config: dict[str, Any] = Field(default_factory=dict)
    action: RuleAction
    scope_filter: str | None = None
    layer: RuleLayer
    owner_id: str | None = None
    # Required field — populated by the service layer from the ORM row.
    # Rules are per-tenant (Phase 3 of #46).
    tenant_id: str
    override: bool
    enabled: bool
    priority: int
    created_at: datetime
    updated_at: datetime


class CurationResult(BaseModel):
    """Curation outcome returned alongside the memory from write_memory.

    When blocked=True the memory was not persisted. The reason and detail fields
    explain why. nearest_id/nearest_score are populated for embedding-tier rules
    that found a near-duplicate.
    """

    blocked: bool = False
    reason: str | None = None
    detail: str | None = None
    similar_count: int = 0
    nearest_id: uuid.UUID | None = None
    nearest_score: float | None = None
    flags: list[str] = Field(default_factory=list)


# -- Campaign schemas --


class CampaignCreate(BaseModel):
    """Input schema for creating a campaign."""

    name: str = Field(min_length=1, max_length=255, description="Unique campaign name within the tenant")
    description: str | None = Field(default=None, description="Campaign purpose and context")
    status: CampaignStatus = Field(default=CampaignStatus.ACTIVE)
    default_ttl: timedelta | None = Field(default=None, description="Default TTL for campaign-scoped memories")


class CampaignRead(BaseModel):
    """Output schema for reading a campaign."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None = None
    status: CampaignStatus
    default_ttl: timedelta | None = None
    tenant_id: str
    created_at: datetime
    updated_at: datetime


class CampaignMembershipCreate(BaseModel):
    """Input schema for enrolling a project in a campaign."""

    campaign_id: uuid.UUID
    project_id: str = Field(min_length=1, description="Project identifier to enroll")
    enrolled_by: str = Field(min_length=1, description="User or agent performing enrollment")


class CampaignMembershipRead(BaseModel):
    """Output schema for reading a campaign membership."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    campaign_id: uuid.UUID
    project_id: str
    enrolled_at: datetime
    enrolled_by: str


# -- Project schemas --


class ProjectCreate(BaseModel):
    """Input schema for creating a project."""

    name: str = Field(min_length=1, max_length=255, description="Project identifier")
    description: str | None = Field(default=None, description="Human-readable project description")
    invite_only: bool = Field(default=False, description="If true, users must be explicitly invited")
    tenant_id: str = Field(default="default", description="Tenant this project belongs to")
    created_by: str = Field(min_length=1, description="User or system creating the project")


class ProjectRead(BaseModel):
    """Output schema for reading a project."""

    model_config = ConfigDict(from_attributes=True)

    name: str
    description: str | None
    invite_only: bool
    tenant_id: str
    created_at: datetime
    created_by: str


class ProjectMembershipCreate(BaseModel):
    """Input schema for adding a user to a project."""

    project_id: str = Field(min_length=1, max_length=255, description="Project identifier")
    user_id: str = Field(min_length=1, max_length=255, description="User to enroll")
    role: str = Field(default="member", pattern="^(member|admin)$", description="Role within the project")
    joined_by: str = Field(min_length=1, description="User or agent performing enrollment")


class ProjectMembershipRead(BaseModel):
    """Output schema for reading a project membership."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: str
    user_id: str
    role: str
    joined_at: datetime
    joined_by: str


# -- Role assignment schemas --


class RoleAssignmentCreate(BaseModel):
    """Input schema for assigning a role to a user."""

    user_id: str = Field(min_length=1, max_length=255, description="User to assign the role to")
    role_name: str = Field(min_length=1, max_length=100, description="Role name (e.g., 'sre', 'data-engineer')")
    tenant_id: str = Field(default="default", description="Tenant scope for this assignment")
    assigned_by: str = Field(min_length=1, description="User or agent performing assignment")


class RoleAssignmentRead(BaseModel):
    """Output schema for reading a role assignment."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: str
    role_name: str
    tenant_id: str
    assigned_at: datetime
    assigned_by: str


# -- Conversation schemas --


class ThreadStatus(StrEnum):
    """Lifecycle states for a conversation thread."""

    ACTIVE = "active"
    ARCHIVED = "archived"
    DELETED = "deleted"


class MessageRole(StrEnum):
    """Message role in a conversation thread."""

    USER = "user"
    ASSISTANT = "assistant"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    SYSTEM = "system"


class AccessLevel(StrEnum):
    """Participant access level for conversation threads."""

    READ = "read"
    WRITE = "write"
    ADMIN = "admin"


class PurgeReason(StrEnum):
    """Reason for purging a resource."""

    RETENTION = "retention"
    ADMIN = "admin"
    GDPR = "gdpr"
    SPILL = "spill"


class ConversationThreadCreate(BaseModel):
    """Input schema for creating a conversation thread."""

    scope: MemoryScope
    title: str | None = Field(default=None, description="Optional human-readable thread name")
    a2a_context_id: str | None = Field(default=None, description="A2A contextId for cross-agent threads")
    participant_ids: list[str] = Field(default_factory=list, description="Agent/user identities in this thread")
    participant_access: dict[str, AccessLevel] | None = Field(
        default=None,
        description="Access level per participant: {'agent-id': 'read'|'write'|'admin'}",
    )
    scope_id: str | None = Field(default=None, description="Scope identifier (e.g. project ID)")
    metadata: dict[str, Any] | None = Field(default=None, description="Extensible metadata")

    @field_validator("participant_access")
    @classmethod
    def validate_access_levels(cls, v: dict[str, AccessLevel] | None) -> dict[str, AccessLevel] | None:
        if v is None:
            return v
        for identity, level in v.items():
            if not isinstance(level, str) or level not in ("read", "write", "admin"):
                raise ValueError(f"Invalid access level '{level}' for '{identity}'; must be read, write, or admin")
        return v


class ConversationThreadRead(BaseModel):
    """Output schema for reading a conversation thread."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    title: str | None = None
    a2a_context_id: str | None = None
    scope: MemoryScope
    scope_id: str | None = None
    owner_id: str
    actor_id: str | None = None
    driver_id: str | None = None
    tenant_id: str
    participant_ids: list[str] = Field(default_factory=list)
    participant_access: dict[str, str] | None = None
    status: ThreadStatus = ThreadStatus.ACTIVE
    archived_at: datetime | None = None
    deleted_at: datetime | None = None
    expires_at: datetime | None = None
    retention_policy: dict[str, Any] | None = None
    legal_hold: bool = False
    last_extracted_at: datetime | None = None
    extraction_cursor: int = 0
    metadata: dict[str, Any] | None = Field(default=None, validation_alias="metadata_")
    created_at: datetime
    updated_at: datetime


class ConversationMessageCreate(BaseModel):
    """Input schema for appending a message to a conversation thread."""

    thread_id: uuid.UUID
    role: MessageRole
    content: str | None = Field(default=None, description="Message content (nullable for S3-stored messages)")
    actor_id: str | None = Field(default=None, description="Identity of the user/agent producing this message")
    tool_call_id: str | None = Field(default=None, description="Correlation ID for tool_call/tool_result pairs")
    metadata: dict[str, Any] | None = Field(default=None, description="Extensible metadata")


class ConversationMessageRead(BaseModel):
    """Output schema for reading a conversation message."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    thread_id: uuid.UUID
    sequence_number: int
    role: MessageRole
    actor_id: str | None = None
    storage_type: StorageType = StorageType.INLINE
    content: str | None = None
    content_ref: str | None = None
    content_size: int | None = None
    tool_call_id: str | None = None
    handoff_from_agent_id: str | None = None
    handoff_authorized_by: str | None = None
    handoff_redacted: bool = False
    tenant_id: str
    metadata: dict[str, Any] | None = Field(default=None, validation_alias="metadata_")
    created_at: datetime


class ConversationExtractionRead(BaseModel):
    """Output schema for reading a dreaming extraction provenance record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    memory_node_id: uuid.UUID
    thread_id: uuid.UUID
    source_messages: list[int] = Field(default_factory=list)
    extracted_by: str
    extraction_model: str | None = None
    extraction_prompt_hash: str | None = None
    tenant_id: str
    created_at: datetime


class ConversationExtractionFailureRead(BaseModel):
    """Output schema for reading an extraction failure record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    thread_id: uuid.UUID
    window_start: int
    window_end: int
    attempt_count: int
    last_error: str
    last_attempt_at: datetime
    resolved: bool
    tenant_id: str
    created_at: datetime


class PurgeLogRead(BaseModel):
    """Output schema for reading a purge log entry."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    resource_type: str
    resource_id: uuid.UUID
    purged_by: str
    purged_at: datetime
    reason: PurgeReason
    incident_ref: str | None = None
