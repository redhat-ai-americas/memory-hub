import type { EntityRef } from './entities';
import type { GraphEdge } from './graph';
import type { BreakGlassGrant } from './incident';
import type { Scope } from './session';

/** Where a memory is in its life: live, held by a moderator, or soft-deleted. */
export type MemoryLifecycle = 'active' | 'quarantined' | 'deleted';

/**
 * What this person may do with one memory, decided by Core
 * (memoryhub_core.services.memory_views.capabilities) with the same checks the
 * mutations repeat. A page offers an action only when it is true.
 */
export interface MemoryCapabilities {
  write: boolean;
  moderate: boolean;
  delete?: boolean;
  quarantine?: boolean;
  /** Release from quarantine (bulk action `restore`). */
  unquarantine?: boolean;
  report_contradiction?: boolean;
  /** The author asks a moderator to bring a removed memory back. */
  request_restore?: boolean;
  /** A moderator asks a second moderator to remove the memory for good. */
  request_hard_delete?: boolean;
  /** Scopes a promotion request may target. */
  promote?: string[];
}

/** An open restore or hard-delete request on a memory; never who raised it, only whether it was you. */
export interface PendingRequest {
  kind: 'restore' | 'hard_delete';
  mine: boolean;
}

export interface MemoryRow {
  capabilities: MemoryCapabilities;
  lifecycle?: MemoryLifecycle;
  pending_requests?: PendingRequest[];
  /** #671: authors (and project admins) may delete this row; moderation alone is not enough for shared memories. */
  can_delete?: boolean;
  id: string;
  stub: string;
  content_preview: string;
  scope: Scope;
  scope_id: string | null;
  owner_id: string | null;
  actor_id: string | null;
  driver_id: string | null;
  domains: string[];
  weight: number;
  version: number;
  is_current: boolean;
  status: string;
  content_type: string;
  branch_count: number;
  branch_summary: { type: string; count: number }[];
  open_contradictions: number;
  near_duplicate: number | null;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
  /** End of the memory's validity window; past it the memory is historical. */
  relevant_until?: string | null;
  temporal_status?: 'current' | 'expiring_soon' | 'expired' | null;
  score: number | null;
  entities: EntityRef[];
  /** Admins only: content, domains and entity names were withheld. */
  redacted?: boolean;
  entity_count?: number;
  /** Problems to show on the row: a policy hit (PII, secret), a conflict with a rule, a near-duplicate. */
  flags?: { kind: 'pii' | 'secret' | 'policy' | 'conflict' | 'duplicate'; label: string }[];
}

export interface Facet {
  value: string;
  count: number;
}

export interface BrowseResponse {
  items: MemoryRow[];
  total: number;
  page: number;
  per_page: number;
  search_mode: 'none' | 'semantic' | 'text' | 'metadata';
  metadata_only?: boolean;
  /** #667: scopes whose content this viewer cannot read (admins: user). */
  hidden_scopes?: string[];
  break_glass?: BreakGlassGrant | null;
  tab_counts: { current: number; all: number; quarantined: number; deleted: number };
  facets: {
    scopes: Facet[];
    writers: Facet[];
    projects: Facet[];
    domains: Facet[];
    flags: { contradicted: number; has_branches: number; near_duplicate: number | null };
  };
}

export interface BrowseParams {
  tab?: string;
  q?: string;
  mode?: string;
  scope?: string[];
  actor?: string[];
  project?: string;
  domain?: string[];
  min_weight?: number;
  max_weight?: number;
  created_from?: string;
  created_to?: string;
  branch_type?: string;
  flag?: string[];
  sort?: string;
  order?: string;
  page?: number;
  per_page?: number;
  entity?: string;
}

export interface SavedBrowseQuery {
  id: string;
  name: string;
  filters: Omit<BrowseParams, 'page' | 'per_page'>;
  created_at: string;
  updated_at: string;
}

export interface NodeBrief {
  id: string;
  stub: string;
  scope: Scope;
  scope_id: string | null;
  owner_id: string | null;
  weight: number;
  version: number;
  is_current: boolean;
  status: string;
  created_at: string;
  updated_at: string;
  redacted?: boolean;
  capabilities?: { write: boolean; moderate: boolean };
  lifecycle?: MemoryLifecycle;
}

/** One version of a memory, reauthorized with the memory's own rule. */
export interface MemoryVersionEntry {
  id: string;
  version: number;
  is_current: boolean;
  stub?: string;
  content: string;
  weight: number;
  actor_id: string | null;
  driver_id: string | null;
  owner_id: string | null;
  status?: string;
  created_at: string;
  deleted_at: string | null;
  redacted?: boolean;
}

/** GET /api/memory/{id}/versions. */
export interface MemoryVersionsPage {
  versions: MemoryVersionEntry[];
  total_versions: number;
  has_more: boolean;
  offset: number;
}

/** Visibility and redaction are enforced by the BFF and Core. */
export interface MemoryAccessLog {
  total: number;
  page: number;
  per_page: number;
  days: number;
  items: {
    id: number;
    timestamp: string;
    event_type: string;
    operation: string;
    actor_id: string | null;
    driver_id: string | null;
    actor_type?: 'dashboard' | null;
    decision: string;
  }[];
}

export interface MemorySource {
  source: string;
  upstream_trust_level: string;
  actor_id: string | null;
  created_at: string;
  document_id: string | null;
  conversation_id: string | null;
  extraction_run_id: string | null;
  provenance?: { id: string; content: string; created_at: string }[] | null;
}

export interface MemoryContext {
  memory: NodeBrief & {
    capabilities: MemoryCapabilities;
    pending_requests?: PendingRequest[];
    entities?: EntityRef[];
  /** #671: authors (and project admins) may delete this row; moderation alone is not enough for shared memories. */
  can_delete?: boolean;
    content: string;
    logical_id: string | null;
    parent_id: string | null;
    branch_type: string | null;
    actor_id: string | null;
    driver_id: string | null;
    tenant_id: string;
    domains: string[];
    content_type: string;
    source: string | null;
    metadata: Record<string, unknown> | null;
    upstream_trust_level?: string;
    taint_metadata?: unknown;
    relevant_until?: string | null;
    created_at: string;
    updated_at: string;
    deleted_at: string | null;
    expires_at: string | null;
    embedding_dims: number | null;
    injection: 'full' | 'stub';
    full_content_threshold: number;
  };
  versions: MemoryVersionEntry[];
  total_versions?: number;
  branches: { id: string; branch_type: string | null; stub?: string; content: string; actor_id: string | null; created_at: string; redacted?: boolean }[];
  relationships: {
    id: string;
    type: string;
    direction: 'in' | 'out';
    created_by: string | null;
    created_at: string;
    other: NodeBrief;
  }[];
  relationships_omitted: number;
  contradictions: {
    id: string;
    observed_behavior: string;
    confidence: number;
    reporter: string | null;
    created_at: string;
    resolved: boolean;
  }[];
  contradiction_threshold: number;
  similar: (NodeBrief & { score: number })[];
  access_count: number;
}

/** GET /api/memory/{id}. */
export interface MemoryRecord {
  id: string;
  content: string;
  stub: string;
  scope: string;
  weight: number;
  branch_type: string | null;
  owner_id: string | null;
  version: number;
  is_current: boolean;
  parent_id: string | null;
  metadata: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
  expires_at: string | null;
  children_count: number;
  relationships: GraphEdge[];
}

/** GET /api/memory/{id}/history. */
export interface MemoryVersion {
  id: string;
  version: number;
  is_current: boolean;
  stub: string;
  content: string;
  created_at: string;
}

export type TimelineBucket = 'day' | 'week' | 'month';
export type TimelineField = 'created' | 'updated';

/** GET /api/memories/timeline: the browser's selection counted per period (UTC). */
export interface TimelineResponse {
  bucket: TimelineBucket;
  field: TimelineField;
  buckets: { start: string; count: number }[];
  total: number;
  /** More periods than the server returns; the oldest are left out. */
  truncated: boolean;
}

/** Browse filters plus the period; `from` and `to` bound the periods (dates, UTC). */
export type TimelineParams = Omit<BrowseParams, 'sort' | 'order' | 'page' | 'per_page'> & {
  bucket?: TimelineBucket;
  field?: TimelineField;
  from?: string;
  to?: string;
};

/** One authorized memory in the point timeline; hidden content and people are redacted by Core. */
export interface TimelineItem {
  id: string;
  at: string;
  scope: string;
  scope_id: string | null;
  stub: string;
  weight: number;
  created_at: string;
  updated_at: string;
  version: number;
  owner_id: string | null;
  domains: string[];
  redacted: boolean;
}

export interface TimelinePointsResponse {
  items: TimelineItem[];
  total: number;
  first: string | null;
  now: string;
  truncated: boolean;
}

export type TimelinePointsParams = Omit<BrowseParams, 'sort' | 'order' | 'page' | 'per_page'> & {
  days?: 0 | 7 | 30 | 90 | 365;
  field?: TimelineField;
  max_items?: number;
};

export interface MemorySource {
  linked: boolean;
  redacted?: boolean;
  document_deleted?: boolean;
  document_id?: string | null;
  title?: string | null;
  status?: 'ok' | 'moved' | 'changed';
  version?: number;
  linked_version?: number;
  before?: string;
  passage?: string;
  snippet?: string;
  after?: string;
}
