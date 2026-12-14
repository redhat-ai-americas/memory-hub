import type { Scope } from './session';

export interface SearchRequest {
  explain?: string[];
  query: string;
  focus?: string;
  identity?: string;
  project?: string;
  mode: 'full' | 'index' | 'full_only';
  max_results: number;
  session_focus_weight: number;
  weight_threshold: number;
  max_response_tokens: number;
  current_only: boolean;
  include_branches: boolean;
  rerank: boolean;
  temporal_status?: 'current' | 'expired' | 'all';
}

export interface SearchResult {
  rank: number;
  downgraded?: boolean;
  id: string;
  scope: Scope;
  scope_id: string | null;
  owner_id: string | null;
  stub: string;
  content: string | null;
  delivery: 'full' | 'stub';
  weight: number;
  version: number;
  relevant_until?: string | null;
  temporal_status?: string | null;
  historical?: boolean;
  scores: {
    vector: number | null;
    text: number | null;
    focus: number | null;
    rrf: number;
    rerank: number | null;
    weight: number;
  };
  tokens: number;
}

export interface SearchResponse {
  run_as: string;
  retrieval: 'vector' | 'text';
  rerank: 'on' | 'off' | 'unavailable' | 'not_configured';
  stages: { name: string; ms: number; detail?: string }[];
  total_ms: number;
  candidates: number;
  omitted_count: number;
  weight_filtered: number;
  returned: number;
  full_count: number;
  stub_count: number;
  tokens: number;
  results: SearchResult[];
  assembled_context: string;
  funnel?: FunnelStage[];
  dropped?: DroppedMemory[];
  hidden_dropped?: Record<string, number>;
  explain?: ExplainResult[];
}

export type FunnelKey = 'matched' | 'filters' | 'rbac' | 'weight' | 'limit' | 'budget';

export interface FunnelStage {
  key: FunnelKey;
  label: string;
  count: number;
  dropped?: number;
  downgraded?: number;
}

export interface DroppedMemory {
  id: string;
  stub: string;
  scope: Scope;
  scope_id: string | null;
  owner_id: string | null;
  weight: number;
  version: number;
  stage: FunnelKey;
  reason: string;
  detail: string;
  score?: number;
  rank?: number;
}

export interface ExplainResult {
  id: string;
  found: boolean;
  stub?: string;
  scope?: Scope;
  weight?: number;
  stage: FunnelKey | 'returned' | 'missing' | 'deleted';
  detail: string;
  rank?: number;
  similarity?: number;
}

export interface CheckMetrics {
  expected: number;
  found: number;
  hit: boolean;
  recall: number | null;
  precision: number;
  mrr: number;
  first_rank: number | null;
}

export interface SavedQuery {
  id: string;
  owner: string;
  name: string;
  request: Omit<SearchRequest, 'explain'>;
  expected: string[];
  visibility: 'private' | 'project';
  project: string | null;
  created_at: string;
  updated_at: string;
  last_result: (CheckMetrics & { at: string }) | null;
  mine: boolean;
  is_check: boolean;
}

export interface CheckResult {
  query_id: string;
  name: string;
  query: string;
  returned: string[];
  metrics: CheckMetrics;
  missing: ExplainResult[];
  total_ms: number;
  funnel: FunnelStage[];
}

export interface CheckSummary {
  checks: number;
  hit_rate?: number;
  recall?: number;
  precision?: number;
  mrr?: number;
  p50_ms?: number;
  failing?: number;
}

export interface CheckRun {
  id: string;
  started_at: string;
  duration_ms: number;
  trigger: string;
  summary: CheckSummary;
  results?: CheckResult[];
}

export interface ChecksOverview {
  checks: SavedQuery[];
  queries: SavedQuery[];
  last: CheckRun | null;
  runs: CheckRun[];
}

export interface SearchHealth {
  days: number;
  scope: 'own' | 'tenant';
  runs: number;
  sources?: Record<string, number>;
  vector_share?: number;
  rerank?: Record<string, number>;
  latency?: { p50: number; p95: number };
  stages?: { name: string; p50: number }[];
  avg?: { matched: number; returned: number; tokens: number };
  cut?: Record<'filters' | 'rbac' | 'weight' | 'limit' | 'budget', number>;
  empty_share?: number;
  by_day: { date: string; runs: number }[];
  /** Optional, newer servers: tenant-wide retrieval health extras. */
  success_rate?: number;
  zero_result_share?: number;
  stale_filtered?: number;
  stages_p95?: { name: string; p95: number }[];
  share?: { vector?: number; lexical?: number; rerank_changed_top1?: number; fallback_no_rerank?: number };
  cut_extra?: { superseded?: number; index_lag?: number };
  index_backlog?: number;
}
