import type { EntityRef } from './entities';
import type { GraphEdge } from './graph';
import type { BreakGlassGrant } from './incident';
import type { Scope } from './session';

export interface MemoryRow {
  capabilities: { write: boolean; moderate: boolean };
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
}

export interface MemoryContext {
  memory: NodeBrief & {
    capabilities: { write: boolean; moderate: boolean };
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
  versions: {
    id: string;
    version: number;
    is_current: boolean;
    content: string;
    weight: number;
    actor_id: string | null;
    driver_id: string | null;
    owner_id: string | null;
    created_at: string;
    deleted_at: string | null;
  }[];
  branches: { id: string; branch_type: string | null; content: string; actor_id: string | null; created_at: string }[];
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

export interface TimelineItem {
  id: string;
  stub: string;
  scope: Scope;
  scope_id: string | null;
  owner_id: string;
  weight: number;
  version: number;
  domains: string[];
  created_at: string;
  updated_at: string;
  at: string;
  redacted?: boolean;
}

export interface TimelineResponse {
  items: TimelineItem[];
  total: number;
  truncated: boolean;
  by: 'created' | 'updated';
  days: number;
  first: string | null;
  now: string;
  metadata_only: boolean;
}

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
