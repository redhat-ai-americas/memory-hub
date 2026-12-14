import type { AuditEvent } from './audit';
import type { Scope } from './session';

/** GET /api/overview: the same Core aggregates for User and Admin. */
export interface OverviewSnapshot {
  range_days: 1 | 7 | 30;
  activity_period: OverviewRange;
  activity_bucket_seconds: number;
  visibility: 'own' | 'service_and_self';
  memories: { current: number; new_7d: number; previous_7d: number };
  scopes: { scope: string; count: number }[];
  categories: { name: string; memory_count: number }[];
  /** Total distinct visible memory-to-domain assignments, including unlisted names. */
  category_assignments_total: number;
  /** Number of distinct visible domain names before the display limit. */
  category_names_total: number;
  activity: { date: string; writes: number; searches: number }[];
  searches: { last_24h: number };
  agent_usage: null | { days: number; served: number; used: number; skipped: number; full: number; use_rate: number | null; memories_served: number };
  /** Admin only. Already filtered in Core by the admin audit policy. */
  service_identities: number | null;
  /** Number of agents bound to the signed-in person; absent for administrators. */
  my_agents: number | null;
  policy_blocks_7d: number | null;
  actor_activity: { actor: string; kind: 'self' | 'service'; writes: number; searches: number }[];
  recent: { id: number; timestamp: string; event_type: string; actor_id: string; scope: string; memory_id: string | null; memory_stub?: string | null; decision: 'allowed' | 'denied' }[];
}

export interface SearchComponentHealth {
  embedding: { configured: boolean; available: boolean; error: string | null };
  reranker: { configured: boolean; available: boolean; error: string | null };
  retrieval: 'vector' | 'text';
}

export type OverviewRange = 'all' | '1h' | '12h' | '1d' | '7d' | '30d';

export interface HealthItem {
  key: string;
  name: string;
  status: 'healthy' | 'degraded' | 'down' | 'not_configured' | 'idle';
  detail: string | null;
  latency_ms: number | null;
}

export interface Overview {
  tenant_id: string;
  generated_at: string;
  memories: { current: number; new_7d: number; growth_pct: number | null };
  agents: { total: number; active_now: number; source: 'auth' | 'memory' };
  searches: { last_24h: number; p95_latency_ms: number | null };
  contradictions: {
    open: number;
    over_threshold: number;
    threshold: number;
    /** Open contradictions on records the viewer can read (newest first). */
    items?: OverviewContradiction[];
  };
  /** Admin: limits and governance work waiting; every field optional on older backends. */
  governance?: {
    storage_quota_pct?: number | null;
    storage_quota_limit?: number | null;
    indexing_backlog?: number | null;
    indexing_failed?: number | null;
    policy_blocks_7d?: number | null;
    quarantined?: number | null;
    pending_hard_deletes?: number | null;
    incident_grants?: number | null;
  };
  /** Per-container breakdown for the viewer: personal, each project, organizational… */
  my_scopes?: OverviewScopeRow[];
  approvals: { enterprise_pending: number; pending_total: number };
  scopes: { scope: Scope; count: number; pending: number }[];
  categories: { name: string; memory_count: number }[];
  category_assignments_total: number;
  category_names_total: number;
  /** Bucket start (ISO, UTC) with counts for that bucket. */
  activity: { date: string; searches: number; writes: number }[];
  activity_range: OverviewRange;
  activity_bucket_seconds: number;
  activity_source: 'audit' | 'memory';
  recent: AuditEvent[];
  recent_source: 'audit' | 'memory';
  health: HealthItem[];
  context_assembly: { avg_tokens: number | null; prefix_hit_rate: number | null };
}

export interface OverviewContradiction {
  id: string;
  title: string;
  memory_id: string;
  scope: Scope;
  scope_id: string | null;
  /** Display name of the project or campaign, when there is one. */
  scope_label?: string | null;
  memories: number;
}

export interface OverviewScopeRow {
  scope: Scope;
  scope_id: string | null;
  label: string;
  count: number;
  /** read: the viewer reads this container but cannot write to it. */
  access: 'write' | 'read';
}

/** GET /api/stats. */
export interface StatsResponse {
  total_memories: number;
  scope_counts: { scope: string; count: number }[];
  recent_activity: { id: string; stub: string; scope: string; owner_id: string | null; updated_at: string; action: 'created' | 'updated' | string }[];
  mcp_health: boolean;
}
