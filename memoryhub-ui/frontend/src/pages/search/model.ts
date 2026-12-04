import type { DisableableSignal, ExplainStage, FunnelKey, SearchRequest, SearchResult, SearchSignal } from '@/types/search';
import { SEARCH_MAX_RESULTS } from '@/types/search';

/** The playground form: the request without pagination and explain, which each run sets. */
export type SearchForm = Omit<SearchRequest, 'offset' | 'explain'>;

/** search_memory's defaults, so an untouched form runs the call an agent makes. */
export const defaultForm = (query = ''): SearchForm => ({
  query,
  scope: undefined,
  project: '',
  identity: '',
  domains: [],
  entities: [],
  content_type: undefined,
  source: '',
  exclude_source: '',
  current_only: true,
  weight_threshold: 0,
  temporal_status: undefined,
  focus: '',
  session_focus_weight: 0.4,
  rerank: true,
  domain_boost_weight: 0.3,
  graph_depth: 0,
  graph_relationship_types: [],
  graph_boost_weight: 0.2,
  disabled_signals: [],
  retrieval_unit: undefined,
  mode: 'full',
  max_results: 10,
  max_response_tokens: 4000,
  include_branches: false,
});

const text = (v?: string) => v?.trim() || undefined;
const list = (v?: string[]) => (v && v.length ? v : undefined);

/** The request body: empty optional fields are left out so the BFF applies its defaults. */
export const toRequest = (form: SearchForm, { offset = 0, explain = [] as string[], ownerFilter = true } = {}): SearchRequest => ({
  ...form,
  query: form.query.trim(),
  project: text(form.project),
  identity: ownerFilter ? text(form.identity) : undefined,
  focus: text(form.focus),
  source: text(form.source),
  exclude_source: text(form.exclude_source),
  domains: list(form.domains),
  entities: list(form.entities),
  graph_relationship_types: list(form.graph_relationship_types),
  max_results: Math.min(form.max_results, SEARCH_MAX_RESULTS - offset),
  offset,
  explain,
});

export const splitList = (v: string) =>
  v
    .split(',')
    .map((x) => x.trim())
    .filter(Boolean);

export const SIGNALS: { key: SearchSignal; label: string; color: string }[] = [
  { key: 'query', label: 'Query', color: '#0066cc' },
  { key: 'keyword', label: 'Keyword', color: '#5e40be' },
  { key: 'focus', label: 'Focus', color: '#009596' },
  { key: 'domain', label: 'Domain', color: '#ca6c0f' },
  { key: 'graph', label: 'Graph', color: '#3d7317' },
];
export const signalMeta = (key: string) => SIGNALS.find((s) => s.key === key) ?? { key, label: key, color: '#8a8d90' };

/** Signals a person can switch off, in search_memory's disabled_signals names. */
export const TOGGLABLE: { key: Exclude<DisableableSignal, 'reranker'>; label: string; hint: string }[] = [
  { key: 'keyword', label: 'Keyword match', hint: 'Full-text rank blended with the query rank.' },
  { key: 'focus', label: 'Session focus', hint: 'Only with a session focus.' },
  { key: 'domain', label: 'Domain boost', hint: 'Boosts memories tagged with the domains above.' },
  { key: 'graph', label: 'Graph neighbours', hint: 'Only with a session focus and a graph depth.' },
];

export const FUNNEL_COLOR: Record<FunnelKey, string> = {
  matched: '#0066cc',
  filters: '#5e40be',
  limit: '#009596',
  rbac: '#383838',
  page: '#8a8d90',
  weight: '#ca6c0f',
  budget: '#3d7317',
};

export const STAGE_LABEL: Record<ExplainStage, string> = {
  returned: 'Returned',
  branch: 'Nested branch',
  branch_dropped: 'Branch not shown',
  before_offset: 'Earlier page',
  after_page: 'Later page',
  below_limit: 'Below max results',
  filtered: 'Retrieval unit',
  missing: 'Not found',
};

/** Why a result came back as a stub: index mode, the weight threshold or the token budget. */
export const stubReason = (r: SearchResult, mode: SearchForm['mode']): string | null => {
  if (r.delivery === 'full') return null;
  if (mode === 'index') return 'stub · index mode';
  return r.downgraded ? 'stub · token budget' : 'stub · below weight';
};

/** Form fields compared in Compare settings, with their labels. */
export const COMPARED: [keyof SearchForm, string][] = [
  ['query', 'query'],
  ['scope', 'scope'],
  ['project', 'project'],
  ['focus', 'session focus'],
  ['max_results', 'max results'],
  ['weight_threshold', 'weight threshold'],
  ['session_focus_weight', 'focus weight'],
  ['max_response_tokens', 'max tokens'],
  ['mode', 'mode'],
  ['rerank', 'rerank'],
  ['current_only', 'current only'],
  ['include_branches', 'include branches'],
  ['disabled_signals', 'disabled signals'],
];

export const sameValue = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
