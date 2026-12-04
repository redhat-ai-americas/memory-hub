import React, { useEffect, useState } from 'react';
import { api } from '@/api/client';
import { searchApi } from '@/api/search';
import { savedQueriesApi } from '@/api/savedQueries';
import { contextPacksApi } from '@/api/contextPacks';
import { PageHeader, Tabs, useApp } from '@/components/Shell';
import { copyText, Empty, ErrorState, Icon, SkLines, Standby, Tokens, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { HashRoute } from '@/hooks/useHashRoute';
import type { ExplainResult, SavedQuery, SearchResponse, SearchServiceHealth } from '@/types/search';
import { CompareCard } from './Compare';
import { Funnel, WhyNot } from './Explain';
import { defaultForm, signalMeta, toRequest, type SearchForm } from './model';
import { ResultList } from './Results';
import { SavedQueries } from './SavedQueries';
import { SearchFormPanel } from './SearchFormPanel';
import { SnippetCard } from './Snippet';

const STAGE_COLORS = ['#0066cc', '#383838', '#5e40be', '#3d7317'];

/** Embedding and reranker availability, and what search does without them. */
const HealthBanner: React.FC<{ health: SearchServiceHealth | null; error: Error | null; onRetry: () => void }> = ({ health, error, onRetry }) => {
  if (error)
    return (
      <div className="alert warn-a" role="status">
        <Icon.Warn size={18} />
        <span className="sm" style={{ flex: 1 }}>
          Search service health is unknown: {error.message}
        </span>
        <button type="button" className="link-btn sm" onClick={onRetry}>
          Retry
        </button>
      </div>
    );
  if (!health || health.embedding.available) return null;
  return (
    <div className="alert warn-a" role="status">
      <Icon.Warn size={18} />
      <span className="sm" style={{ flex: 1 }}>
        <b>Semantic search is unavailable.</b> {health.fallback}
        {health.embedding.configured ? ` The embedding service reports ${health.embedding.error ?? 'no answer'}.` : ' No embedding service is configured.'}
      </span>
      <button type="button" className="link-btn sm" onClick={onRetry}>
        Check again
      </button>
    </div>
  );
};

const RERANK_TEXT: Record<SearchResponse['rerank'], string> = {
  on: 'reranked by the cross-encoder',
  off: 'rerank off',
  unavailable: 'reranker unavailable',
  not_configured: 'rerank not configured',
};

const SearchPage: React.FC<{ route: HashRoute }> = ({ route }) => {
  const toast = useToast();
  const { standby, me, role } = useApp();
  const ownerFilter = Boolean(me?.capabilities.individual_activity);
  const [form, setForm] = useState<SearchForm>(() => defaultForm(route.params.get('q') || ''));
  const [identities, setIdentities] = useState<{ id: string; label: string }[]>([]);
  const [projects, setProjects] = useState<string[]>([]);
  const [result, setResult] = useState<SearchResponse | null>(null);
  const [ran, setRan] = useState<SearchForm | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [running, setRunning] = useState(false);
  const [tab, setTab] = useState<'ranked' | 'context' | 'json'>('ranked');
  const [why, setWhy] = useState<ExplainResult[]>([]);
  const [whyOpen, setWhyOpen] = useState(false);
  const [compareB, setCompareB] = useState<SearchForm | null>(null);
  const [resultB, setResultB] = useState<SearchResponse | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [loaded, setLoaded] = useState<SavedQuery | null>(null);
  const [packSaving, setPackSaving] = useState(false);
  const health = useApi(() => searchApi.searchHealth(), []);

  useEffect(() => {
    // GET /api/users: for a user, their own identities and agents; an identity only narrows the search.
    if (ownerFilter)
      api
        .users()
        .then((rows) => setIdentities(rows.map((u) => ({ id: u.owner_id, label: `${u.name} (${u.identity_type})` }))))
        .catch(() => undefined);
    // Project context must be a project the viewer is a member of.
    api
      .projects(false)
      .then((r) => setProjects(r.items.filter((p) => p.my_role).map((p) => p.name)))
      .catch(() => undefined);
  }, [ownerFilter]);

  const set = <K extends keyof SearchForm>(k: K, v: SearchForm[K]) => setForm((f) => ({ ...f, [k]: v }));

  const run = async ({ body = form, offset = 0, explain }: { body?: SearchForm; offset?: number; explain?: string[] } = {}) => {
    if (!body.query.trim()) return;
    setRunning(true);
    setError(null);
    setExpanded(false);
    try {
      const ids = explain ?? why.map((w) => w.id);
      const res = await searchApi.search(toRequest(body, { offset, explain: ids, ownerFilter }));
      setResult(res);
      setRan(body);
      setWhy(res.explain ?? []);
      if (compareB) setResultB(await searchApi.search(toRequest({ ...compareB, query: compareB.query || body.query }, { ownerFilter })));
    } catch (err) {
      setError(err instanceof Error ? err : new Error(String(err)));
    } finally {
      setRunning(false);
    }
  };

  const loadQuery = (query: SavedQuery) => {
    const next = { ...defaultForm(), ...query.request } as SearchForm;
    setForm(next);
    setLoaded(query);
    void run({ body: next, explain: query.expected });
  };

  const savedId = route.params.get('saved');
  useEffect(() => {
    if (!savedId) return;
    savedQueriesApi.list().then(({ items }) => {
      const query = items.find((item) => item.id === savedId);
      if (query) loadQuery(query);
    }).catch(() => undefined);
    // A shared check link loads once when its ID changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [savedId]);

  const toggleExpected = async (id: string) => {
    if (!loaded?.mine) return;
    const expected = loaded.expected.includes(id) ? loaded.expected.filter((item) => item !== id) : [...loaded.expected, id];
    try {
      await savedQueriesApi.update(loaded.id, { expected });
      setLoaded({ ...loaded, expected, is_check: expected.length > 0 });
    } catch (cause) {
      toast(cause instanceof Error ? cause.message : String(cause), 'err');
    }
  };

  const saveAsPack = async () => {
    if (!result || !form.query.trim() || packSaving) return;
    setPackSaving(true);
    try {
      await contextPacksApi.create({
        name: form.query.trim().slice(0, 60),
        queries: [{ query: form.query.trim(), max_results: Math.min(form.max_results, 10),
          weight_threshold: form.weight_threshold, project: form.project?.trim() || null }],
        token_budget: Math.min(form.max_response_tokens || 4000, 4000),
      });
      toast('Context pack saved. Open it from Knowledge.');
    } catch (cause) {
      toast(cause instanceof Error ? cause.message : String(cause), 'err');
    } finally {
      setPackSaving(false);
    }
  };

  const results = result?.results ?? [];
  const totalMs = result ? Math.max(1, result.stages.reduce((a, s) => a + s.ms, 0)) : 1;
  const mode = ran?.mode ?? form.mode;
  const budget = ran && ran.mode !== 'full_only' && ran.max_response_tokens > 0 ? ran.max_response_tokens : null;
  const pageSize = ran?.max_results ?? form.max_results;
  const copyMcp = async () => {
    if (!result) return;
    toast((await copyText(result.snippet.mcp)) ? 'MCP call copied.' : 'Copy failed — select the text instead.', 'ok');
  };

  return (
    <>
      <PageHeader
        title="Search playground"
        description={
          <>
            Run <span className="mono">search_memory</span> the way an agent does — the same Core pipeline, filters and ranking — within your own access, and see why
            each result ranked where it did.
            {role === 'admin' && <> As a platform admin you search the scopes you moderate; personal memories are left out.</>}
          </>
        }
        actions={
          <>
            <SavedQueries form={form} projects={projects} ownerFilter={ownerFilter} onLoad={loadQuery} />
            <button type="button" className="btn bs" onClick={copyMcp} disabled={!result} title={result ? undefined : 'Run a search first'}>
              Copy as MCP call
            </button>
          </>
        }
      />
      <div className="body">
        <div className="row-wrap">
          <SearchFormPanel
            form={form}
            set={set}
            onRun={() => void run()}
            running={running}
            standby={standby}
            role={role}
            username={me?.username}
            ownerFilter={ownerFilter}
            identities={identities}
            projects={projects}
            health={health.data}
          />

          <div className="col-main">
            <HealthBanner health={health.data} error={health.error} onRetry={health.reload} />
            {standby ? (
              <div className="card">
                <Standby compact={false}>
                  Pipeline timing, per-signal ranks and the exact context an agent would receive appear here once there is something to search.
                </Standby>
              </div>
            ) : error ? (
              <div className="card">
                <ErrorState error={error} onRetry={() => void run()} title="The search failed" />
              </div>
            ) : !result && !running ? (
              <div className="card">
                <Empty title="Run a search">
                  Enter a query to search within your access. You will see each stage’s timing, which signals ranked every result, and where the rest were cut.
                </Empty>
              </div>
            ) : running && !result ? (
              <>
                <div className="card">
                  <SkLines lines={2} />
                </div>
                <div className="card">
                  <SkLines lines={8} />
                </div>
              </>
            ) : (
              result && (
                <>
                  {result.retrieval === 'text' && (
                    <div className="alert warn-a" role="status">
                      <Icon.Warn size={18} />
                      <span className="sm">
                        <b>Keyword fallback.</b> {result.fallback_reason ?? 'Embeddings were unavailable.'} Results are ranked by full-text match under the same filters and
                        access.
                      </span>
                    </div>
                  )}
                  {result.pivot?.suggested && (
                    <div className="alert" role="note">
                      <Icon.Info size={16} />
                      <span className="sm">
                        <b>The query has drifted from the session focus.</b> {result.pivot.reason} An agent would be told to consider a new focus.
                      </span>
                    </div>
                  )}

                  <div className="card">
                    <div className="ch">
                      <h2 data-h="3">Pipeline · {Math.round(result.total_ms)} ms</h2>
                      <span className="sm muted">
                        {result.returned} returned · {result.full_count} full · {result.stub_count} stubs · <Tokens n={result.tokens} />
                        {budget ? ` of ${budget.toLocaleString('en-US')} budget` : ' · no budget'}
                      </span>
                    </div>
                    <div className="pipe" role="img" aria-label={result.stages.map((s) => `${s.name} ${s.ms} ms`).join(', ')}>
                      {result.stages.map((s, i) => (
                        <div key={s.name} style={{ flex: Math.max(s.ms, 0.5), background: STAGE_COLORS[i % STAGE_COLORS.length] }} title={`${s.name} ${s.ms} ms`}>
                          {s.ms / totalMs > 0.12 ? `${s.name} · ${Math.round(s.ms)} ms` : s.ms / totalMs > 0.06 ? s.name : ''}
                        </div>
                      ))}
                    </div>
                    {budget !== null && (
                      <div className="meter" title="Estimated tokens delivered against max_response_tokens">
                        <i style={{ width: `${Math.min(100, (result.tokens / budget) * 100)}%` }} />
                      </div>
                    )}
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 14, fontSize: 12, marginTop: 10 }} className="muted">
                      <span>{result.retrieval === 'vector' ? 'vector retrieval' : 'keyword fallback'}</span>
                      <span>{result.ranking_path} ranking</span>
                      {Object.entries(result.weights).length > 0 && (
                        <span>
                          weights{' '}
                          {Object.entries(result.weights)
                            .map(([k, v]) => `${signalMeta(k).label.toLowerCase()} ${(v ?? 0).toFixed(2)}`)
                            .join(' · ')}
                        </span>
                      )}
                      <span className={result.rerank === 'unavailable' ? 'warn' : undefined}>{RERANK_TEXT[result.rerank]}</span>
                      {result.reranker_fallback_reason && <span className="warn">{result.reranker_fallback_reason}</span>}
                      {result.graph_neighbors_added > 0 && <span>{result.graph_neighbors_added} graph neighbours added</span>}
                      {result.graph_fallback_reason && <span className="warn">{result.graph_fallback_reason}</span>}
                      {result.disabled_signals.length > 0 && <span>disabled: {result.disabled_signals.join(', ')}</span>}
                      <span>run as {result.run_as}</span>
                    </div>
                  </div>

                  {loaded && <div className="alert" role="status">
                    <span style={{ flex: 1 }}><b>{loaded.name}</b> · saved query{loaded.mine ? '' : ` by ${loaded.owner}`}
                      {loaded.is_check ? ` · retrieval check with ${loaded.expected.length} expected ${loaded.expected.length === 1 ? 'memory' : 'memories'}` : ''}
                    </span>
                    {loaded.is_check && <a href="#/quality?tab=checks" className="sm">Retrieval checks</a>}
                    <button type="button" className="link-btn sm" onClick={() => setLoaded(null)}>Close</button>
                  </div>}

                  <Funnel result={result} />

                  <WhyNot
                    items={why}
                    open={whyOpen}
                    setOpen={setWhyOpen}
                    onAsk={(id) => void run({ body: ran ?? form, offset: result.offset, explain: [...why.map((w) => w.id).filter((x) => x !== id), id] })}
                    onClear={() => setWhy([])}
                  />

                  {compareB && (
                    <CompareCard
                      a={form}
                      b={compareB}
                      setB={setCompareB}
                      resA={result}
                      resB={resultB}
                      running={running}
                      onRun={() => void run()}
                      onClose={() => {
                        setCompareB(null);
                        setResultB(null);
                      }}
                    />
                  )}

                  <div className="card">
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', gap: 10, flexWrap: 'wrap' }}>
                      <Tabs
                        inCard
                        label="Result views"
                        value={tab}
                        onChange={setTab}
                        tabs={[
                          { value: 'ranked', label: 'Ranked results', count: results.length },
                          { value: 'context', label: 'Assembled context' },
                          { value: 'json', label: 'Raw JSON' },
                        ]}
                      />
                      <span style={{ display: 'flex', gap: 8, marginBottom: 10, flexWrap: 'wrap' }}>
                        {!compareB && <button type="button" className="btn bl sm" onClick={() => setCompareB({ ...form })}>Compare settings</button>}
                        {me?.labs && <button type="button" className="btn bl sm" disabled={!results.length || packSaving}
                          onClick={() => void saveAsPack()}>{packSaving ? 'Saving…' : 'Save as context pack'}</button>}
                      </span>
                    </div>
                    {tab === 'ranked' &&
                      (results.length === 0 ? (
                        <Empty compact title="No results">
                          {result.offset > 0
                            ? 'This page is past the last result. Go back a page.'
                            : (ran?.identity ?? '').trim()
                              ? `Nothing you may read matched this query among memories owned by ${(ran?.identity ?? '').trim()}. Clear the owner filter or try fewer words.`
                              : 'Nothing matched this query among the memories you may read. Try fewer words or fewer filters.'}
                        </Empty>
                      ) : (
                        <ResultList results={results} mode={mode} expanded={expanded} onExpand={() => setExpanded(true)}
                          expected={loaded ? new Set(loaded.expected) : undefined}
                          onToggleExpected={loaded?.mine && me?.labs ? (id) => void toggleExpected(id) : undefined} />
                      ))}
                    {tab === 'context' && <pre>{result.assembled_context || '(empty)'}</pre>}
                    {tab === 'json' && <pre className="small">{JSON.stringify(result, null, 2)}</pre>}
                    <nav className="pager-row" aria-label="Result pages">
                      <span className="sm muted">
                        {results.length
                          ? `Ranks ${result.offset + 1}–${result.offset + results.length} of ${result.total_matching.toLocaleString()} matching`
                          : `${result.total_matching.toLocaleString()} matching`}
                      </span>
                      <span style={{ display: 'flex', gap: 6 }}>
                        <button
                          type="button"
                          className="btn bg sm"
                          disabled={running || result.offset === 0}
                          onClick={() => ran && void run({ body: ran, offset: Math.max(0, result.offset - pageSize) })}
                        >
                          Previous page
                        </button>
                        <button
                          type="button"
                          className="btn bg sm"
                          disabled={running || result.next_offset === null}
                          onClick={() => ran && result.next_offset !== null && void run({ body: ran, offset: result.next_offset })}
                        >
                          Next page
                        </button>
                      </span>
                    </nav>
                  </div>

                  <SnippetCard snippet={result.snippet} />
                </>
              )
            )}
          </div>
        </div>
      </div>
    </>
  );
};

export default SearchPage;
