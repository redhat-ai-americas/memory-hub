// Search playground (#714): request and response of POST /api/search and
// GET /api/search/health, mirroring memoryhub-ui/backend/src/search_adapter.py.
// The playground runs the same Core pipeline as the MCP search_memory tool.

import type { Scope } from './session';

export type SearchScope = 'user' | 'project' | 'campaign' | 'role' | 'organizational' | 'enterprise';
export type SearchMode = 'full' | 'index' | 'full_only';
export type SearchSignal = 'query' | 'focus' | 'keyword' | 'domain' | 'graph';
export type DisableableSignal = 'reranker' | 'focus' | 'keyword' | 'domain' | 'graph';
export type ContentType = 'experiential' | 'knowledge' | 'behavioral' | 'procedural';
export type TemporalStatus = 'current' | 'expired' | 'expiring_soon' | 'all';
export type RetrievalUnit = 'facts' | 'chunks' | 'parents' | 'auto';

/** Upper bound for offset + max_results, the same cap as search_memory. */
export const SEARCH_MAX_RESULTS = 200;

export interface SearchRequest {
  query: string;
  // Filters
  scope?: SearchScope;
  project?: string;
  /** Owner filter: one of the person's own identities. Refused for admins. */
  identity?: string;
  domains?: string[];
  entities?: string[];
  content_type?: ContentType;
  source?: string;
  exclude_source?: string;
  current_only: boolean;
  weight_threshold: number;
  temporal_status?: TemporalStatus;
  // Ranking
  focus?: string;
  session_focus_weight: number;
  rerank: boolean;
  domain_boost_weight: number;
  graph_depth: number;
  graph_relationship_types?: string[];
  graph_boost_weight: number;
  disabled_signals: DisableableSignal[];
  retrieval_unit?: RetrievalUnit;
  return_chunks?: boolean;
  // Response
  mode: SearchMode;
  max_results: number;
  offset: number;
  max_response_tokens: number;
  include_branches: boolean;
  explain?: string[];
}

export interface SignalScore {
  /** 1-based rank of the memory for this signal. */
  rank: number;
  /** The signal's share of the reciprocal-rank-fusion score. */
  contribution: number;
}

export interface SearchHit {
  id: string;
  scope: Scope;
  scope_id: string | null;
  /** Null when the viewer may not see who wrote it (admins). */
  owner_id: string | null;
  stub: string;
  content: string | null;
  delivery: 'full' | 'stub';
  content_truncated: boolean;
  weight: number;
  version: number;
  branch_type: string | null;
  relevant_until?: string | null;
  temporal_status?: string | null;
  historical?: boolean;
  scores: {
    vector: number | null;
    text: number | null;
    focus: number | null;
    rrf: number | null;
    rerank: number | null;
    relevance: number;
    weight: number;
  };
  signals: Partial<Record<SearchSignal, SignalScore>>;
  top_signal: SearchSignal | null;
  reranked: boolean;
}

export interface SearchResult extends SearchHit {
  rank: number;
  /** A full result the token budget delivered as a stub. */
  downgraded: boolean;
  tokens: number;
  branches: SearchHit[];
}

export type FunnelKey = 'matched' | 'filters' | 'limit' | 'rbac' | 'page' | 'weight' | 'budget';
export interface FunnelStage {
  key: FunnelKey;
  label: string;
  count: number;
  dropped?: number;
  downgraded?: number;
}

export type ExplainStage =
  | 'returned'
  | 'branch'
  | 'branch_dropped'
  | 'before_offset'
  | 'after_page'
  | 'below_limit'
  | 'filtered'
  | 'missing';

export interface ExplainResult {
  id: string;
  found: boolean;
  stage: ExplainStage;
  detail: string;
  rank?: number;
  stub?: string;
  scope?: Scope;
  weight?: number;
  signals?: Partial<Record<SearchSignal, SignalScore>>;
}

export interface SearchSnippet {
  mcp: string;
  sdk: string;
  /** Options set in this search that the Python SDK does not accept. */
  sdk_unsupported: string[];
}

export type RerankStatus = 'on' | 'off' | 'unavailable' | 'not_configured';

export interface SearchResponse {
  run_as: string;
  /** "text" when embeddings were unavailable and full-text ranking was used. */
  retrieval: 'vector' | 'text';
  fallback_reason: string | null;
  rerank: RerankStatus;
  reranker_fallback_reason: string | null;
  ranking_path: 'plain' | 'focus' | 'keyword' | 'weight_order';
  weights: Partial<Record<SearchSignal, number>>;
  disabled_signals: string[];
  pivot: { suggested: boolean; reason: string | null } | null;
  graph_neighbors_added: number;
  graph_fallback_reason: string | null;
  stages: { name: string; ms: number; detail?: string }[];
  total_ms: number;
  total_matching: number;
  offset: number;
  has_more: boolean;
  next_offset: number | null;
  candidates: number;
  omitted_count: number;
  weight_filtered: number;
  returned: number;
  full_count: number;
  stub_count: number;
  tokens: number;
  results: SearchResult[];
  assembled_context: string;
  funnel: FunnelStage[];
  explain: ExplainResult[];
  snippet: SearchSnippet;
}

export interface ServiceProbe {
  configured: boolean;
  available: boolean;
  error: string | null;
  latency_ms: number | null;
}

/** GET /api/search/health: whether search can embed and rerank right now. */
export interface SearchServiceHealth {
  embedding: ServiceProbe;
  reranker: ServiceProbe;
  retrieval: 'vector' | 'text';
  rerank: 'on' | 'unavailable' | 'not_configured';
  fallback: string | null;
  checked_at: string;
}

// Saved queries and retrieval checks (#716, #733) build on the playground request.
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
  scope: 'own' | 'service_and_own';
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
