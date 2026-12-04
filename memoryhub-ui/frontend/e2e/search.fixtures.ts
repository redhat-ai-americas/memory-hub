/**
 * Search playground (#714) mock answers, shaped like
 * memoryhub-ui/backend/src/search_adapter.py. The response follows the
 * request (pagination, budget, mode, signals) so a test can see an option
 * change what comes back.
 */

import type { BffFixture, Role } from './fixtures';

export const SEARCH_TOTAL = 12;
const TOKENS_PER_FULL = 30;
const TOKENS_PER_STUB = 6;

type Body = {
  query?: string;
  offset?: number;
  max_results?: number;
  max_response_tokens?: number;
  mode?: 'full' | 'index' | 'full_only';
  weight_threshold?: number;
  focus?: string;
  rerank?: boolean;
  disabled_signals?: string[];
  include_branches?: boolean;
  explain?: string[];
  project?: string;
  graph_depth?: number;
};

export const searchHitId = (rank: number) => `aaaaaaaa-0000-4000-8000-${String(rank).padStart(12, '0')}`;

export const searchHealth = (overrides: Record<string, unknown> = {}) => ({
  embedding: { configured: true, available: true, error: null, latency_ms: 4 },
  reranker: { configured: false, available: false, error: null, latency_ms: null },
  retrieval: 'vector',
  rerank: 'not_configured',
  fallback: null,
  checked_at: '2026-11-30T12:00:00+00:00',
  ...overrides,
});

export const searchHealthDown = () =>
  searchHealth({
    embedding: { configured: true, available: false, error: 'ConnectError', latency_ms: 5000 },
    retrieval: 'text',
    fallback: 'Embeddings are unavailable: search ranks by full-text match under the same filters',
  });

export function searchResponse(username: string, raw: unknown, { retrieval = 'vector' as 'vector' | 'text' } = {}) {
  const body = (raw ?? {}) as Body;
  const offset = body.offset ?? 0;
  const size = body.max_results ?? 10;
  const mode = body.mode ?? 'full';
  const focused = Boolean(body.focus);
  const disabled = body.disabled_signals ?? [];
  const keyword = retrieval === 'vector' && !disabled.includes('keyword');
  const weights: Record<string, number> = retrieval === 'text' ? {} : focused ? { query: 0.6, focus: 0.3, ...(keyword ? { keyword: 0.1 } : {}) } : { query: keyword ? 0.85 : 1 };
  if (!focused && keyword) weights.keyword = 0.15;
  const budget = mode === 'full_only' || body.max_response_tokens === 0 ? null : body.max_response_tokens ?? 4000;
  let remaining = budget ?? Infinity;
  let exhausted = false;
  let degraded = 0;
  const ranks = Array.from({ length: Math.max(0, Math.min(size, SEARCH_TOTAL - offset)) }, (_, i) => offset + i + 1);
  const results = ranks.map((rank) => {
    const weight = Math.round((0.95 - rank * 0.05) * 100) / 100;
    const weightStub = mode === 'index' || weight < (body.weight_threshold ?? 0);
    let full = !weightStub;
    if (full && budget !== null) {
      if (!exhausted && TOKENS_PER_FULL <= remaining) remaining -= TOKENS_PER_FULL;
      else {
        exhausted = true;
        full = false;
        degraded += 1;
      }
    }
    const signals: Record<string, { rank: number; contribution: number }> = {};
    for (const [name, w] of Object.entries(weights)) signals[name] = { rank: name === 'keyword' ? SEARCH_TOTAL + 1 - rank : rank, contribution: Math.round((w / (60 + rank)) * 1e6) / 1e6 };
    const top = Object.entries(signals).sort((a, b) => b[1].contribution - a[1].contribution)[0]?.[0] ?? null;
    const stub = `Lighthouse note ${rank}`;
    return {
      rank,
      id: searchHitId(rank),
      scope: 'project',
      scope_id: body.project || 'atlas-planner',
      owner_id: 'atlas-planner',
      stub,
      content: full ? `${stub}: full text.` : null,
      delivery: full ? 'full' : 'stub',
      content_truncated: false,
      weight,
      version: 1,
      branch_type: null,
      relevant_until: null,
      temporal_status: 'current',
      historical: false,
      scores: { vector: signals.query?.contribution ?? null, text: signals.keyword?.contribution ?? null, focus: signals.focus?.contribution ?? null, rrf: retrieval === 'text' ? null : 0.02 - rank / 1000, rerank: null, relevance: 0.9 - rank / 100, weight },
      signals,
      top_signal: top,
      reranked: false,
      downgraded: !weightStub && !full,
      tokens: full ? TOKENS_PER_FULL : TOKENS_PER_STUB,
      branches:
        body.include_branches && rank === offset + 1
          ? [{ id: searchHitId(900 + rank), scope: 'project', scope_id: 'atlas-planner', owner_id: 'atlas-planner', stub: `Rationale for note ${rank}`, content: `Rationale for note ${rank}.`, delivery: 'full', content_truncated: false, weight: 0.5, version: 1, branch_type: 'rationale', historical: false, scores: { vector: null, text: null, focus: null, rrf: null, rerank: null, relevance: 0.5, weight: 0.5 }, signals: {}, top_signal: null, reranked: false }]
          : [],
    };
  });
  const full = results.filter((r) => r.delivery === 'full').length;
  const next = offset + results.length;
  const options = [
    'owner_id=""',
    size !== 10 ? `max_results=${size}` : null,
    body.project ? `project_id="${body.project}"` : null,
    body.graph_depth ? `graph_depth=${body.graph_depth}` : null,
    'raw_results=True',
    disabled.length ? `disabled_signals=${JSON.stringify(disabled)}` : null,
  ].filter(Boolean);
  const explain = (body.explain ?? []).map((id) =>
    id === searchHitId(SEARCH_TOTAL)
      ? { id, found: false, stage: 'below_limit', rank: SEARCH_TOTAL, detail: `Ranked ${SEARCH_TOTAL}; retrieval keeps the top ${offset + size}`, stub: `Lighthouse note ${SEARCH_TOTAL}`, scope: 'project', weight: 0.35, signals: { query: { rank: SEARCH_TOTAL, contribution: 0.011 } } }
      : { id, found: false, stage: 'missing', detail: 'Not among the candidates you can read for this query' },
  );
  return {
    run_as: username,
    retrieval,
    fallback_reason: retrieval === 'text' ? 'embedding service unavailable: ConnectError' : null,
    rerank: body.rerank === false ? 'off' : 'not_configured',
    reranker_fallback_reason: null,
    ranking_path: retrieval === 'text' ? 'keyword' : focused ? 'focus' : 'plain',
    weights,
    disabled_signals: [...disabled, ...(body.rerank === false ? ['reranker'] : [])].sort(),
    pivot: focused ? { suggested: false, reason: null } : null,
    graph_neighbors_added: 0,
    graph_fallback_reason: null,
    stages: [
      { name: 'Core search', ms: 11.2, detail: 'Shared search_memory pipeline with the person’s grants applied in SQL' },
      { name: 'Recheck', ms: 1.3, detail: 'Every returned row re-authorized before delivery' },
    ],
    total_ms: 12.5,
    total_matching: SEARCH_TOTAL,
    offset,
    has_more: next < SEARCH_TOTAL,
    next_offset: next < SEARCH_TOTAL ? next : null,
    candidates: SEARCH_TOTAL,
    omitted_count: SEARCH_TOTAL - next,
    weight_filtered: results.filter((r) => r.delivery === 'stub' && !r.downgraded).length,
    returned: results.length,
    full_count: full,
    stub_count: results.length - full,
    tokens: results.reduce((sum, r) => sum + r.tokens, 0),
    results,
    assembled_context: results.map((r) => r.content ?? r.stub).join('\n\n'),
    funnel: [
      { key: 'matched', label: 'Candidates considered', count: SEARCH_TOTAL },
      { key: 'filters', label: 'Ranked after retrieval unit and chunk expansion', count: SEARCH_TOTAL, dropped: 0 },
      { key: 'limit', label: 'Within the retrieval cut (offset + max_results)', count: next, dropped: SEARCH_TOTAL - next },
      { key: 'rbac', label: 'Readable on recheck', count: next, dropped: 0 },
      { key: 'page', label: 'On this page (branches nested or dropped, offset skipped)', count: results.length, dropped: offset },
      { key: 'weight', label: 'Below weight threshold (stub)', count: results.length, downgraded: results.filter((r) => r.delivery === 'stub' && !r.downgraded).length },
      { key: 'budget', label: 'Within max_response_tokens', count: results.length, downgraded: degraded },
    ],
    explain,
    snippet: {
      mcp: `search_memory(query=${JSON.stringify(body.query ?? '')}, ${options.join(', ')})`,
      sdk: `await client.search(${JSON.stringify(body.query ?? '')}, ${options.filter((o) => !String(o).startsWith('graph_depth')).join(', ')})`,
      sdk_unsupported: body.graph_depth ? ['graph_depth'] : [],
    },
  };
}

/** POST /api/search and GET /api/search/health, picked up by mockBff on its own. */
export default function searchFixture(role: Role): BffFixture {
  const username = role === 'admin' ? 'dosei' : 'mchen';
  const saved: Record<string, unknown>[] = [];
  return {
    routes: [
      ['POST', /^\/api\/search$/],
      ['GET', /^\/api\/search\/health$/],
      ['GET', /^\/api\/saved-queries$/],
      ['POST', /^\/api\/saved-queries$/],
      ['PATCH', /^\/api\/saved-queries\/[^/]+$/],
      ['DELETE', /^\/api\/saved-queries\/[^/]+$/],
      ['POST', /^\/api\/context-packs$/],
    ],
    respond: (_role, method, path, _url, body) => {
      if (path === '/api/search') return searchResponse(username, body);
      if (path === '/api/search/health') return searchHealth();
      if (path === '/api/context-packs') return { id: 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee' };
      if (path === '/api/saved-queries' && method === 'GET') return { items: saved, checks: saved.filter((item) => (item.expected as string[]).length > 0).length };
      if (path === '/api/saved-queries' && method === 'POST') {
        const draft = body as Record<string, unknown>;
        const id = `11111111-2222-4333-8444-${String(saved.length + 1).padStart(12, '0')}`;
        saved.push({ ...draft, id, owner: username, expected: draft.expected ?? [], visibility: draft.visibility ?? 'private',
          project: draft.project ?? null, mine: true, is_check: false, created_at: '2026-11-30T12:00:00Z', updated_at: '2026-11-30T12:00:00Z', last_result: null });
        return { id };
      }
      const id = path.split('/').at(-1);
      const index = saved.findIndex((item) => item.id === id);
      if (method === 'DELETE') { if (index >= 0) saved.splice(index, 1); return undefined; }
      if (method === 'PATCH' && index >= 0) {
        Object.assign(saved[index], body);
        saved[index].is_check = ((saved[index].expected as string[]) ?? []).length > 0;
        return { ok: true };
      }
      return null;
    },
  };
}
