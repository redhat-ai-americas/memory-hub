import React, { useState } from 'react';
import { retrievalApi, type CheckDraft } from '@/api/retrieval';
import { EmbedContext, PageHeader, Tabs, useApp } from '@/components/Shell';
import { Empty, ErrorState, Seg, SkLines, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { navigate, type HashRoute } from '@/hooks/useHashRoute';
import type { CheckRun, JobRow, SavedQuery } from '@/types';
import { errorMessage, fmtRelative } from '@/utils/format';
import Search from './Search';

const percent = (value: number | null | undefined) => `${Math.round((value ?? 0) * 100)}%`;
const duration = (value: number | null | undefined) => `${Math.round(value ?? 0)} ms`;
const jobDetail = (job: JobRow) => {
  const detail = job.detail;
  const parts: string[] = [];
  for (const [key, label] of [['insights', 'insights'], ['pages', 'pages rebuilt'], ['sources', 'sources'], ['checks', 'checks']] as const) {
    if (typeof detail[key] === 'number') parts.push(`${detail[key]} ${label}`);
  }
  if (typeof detail.recall === 'number') parts.push(`recall ${percent(detail.recall)}`);
  return parts.join(' · ');
};
const DAYS = [1, 7, 30] as const;
const tabs = ['checks', 'runs', 'health', 'indexing', 'playground', 'jobs', 'errors'] as const;
type Tab = (typeof tabs)[number];

const CheckEditor: React.FC<{ initial?: SavedQuery; close: () => void; saved: () => void }> = ({ initial, close, saved }) => {
  const toast = useToast();
  const [name, setName] = useState(initial?.name ?? '');
  const [query, setQuery] = useState(initial?.request.query ?? '');
  const [expected, setExpected] = useState((initial?.expected ?? []).join('\n'));
  const [maxResults, setMaxResults] = useState(initial?.request.max_results ?? 10);
  const [visibility, setVisibility] = useState<'private' | 'project'>(initial?.visibility ?? 'private');
  const [project, setProject] = useState(initial?.project ?? '');
  const [busy, setBusy] = useState(false);
  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const ids = expected.split(/[\s,]+/).filter(Boolean);
    if (!name.trim() || !query.trim() || ids.length === 0 || (visibility === 'project' && !project.trim())) {
      toast('Name, query, at least one expected memory ID, and a project for shared checks are required.', 'err');
      return;
    }
    const body: CheckDraft = {
      name: name.trim(), request: { ...initial?.request, query: query.trim(), max_results: maxResults },
      expected: ids, visibility, project: visibility === 'project' ? project.trim() : null,
    };
    setBusy(true);
    try {
      if (initial) await retrievalApi.update(initial.id, body);
      else await retrievalApi.create(body);
      toast(initial ? 'Check updated.' : 'Check saved.');
      saved();
    } catch (error) { toast(errorMessage(error), 'err'); }
    finally { setBusy(false); }
  };
  return <section className="card" aria-label="Edit retrieval check">
    <div className="ch"><h2 data-h="3">{initial ? 'Edit check' : 'New retrieval check'}</h2><button className="btn bl" type="button" onClick={close}>Close</button></div>
    <form onSubmit={submit} className="retrieval-form">
      <label>Name <input aria-label="Check name" value={name} onChange={(e) => setName(e.target.value)} maxLength={255} /></label>
      <label>Search query <textarea aria-label="Search query" value={query} onChange={(e) => setQuery(e.target.value)} maxLength={8000} rows={2} /></label>
      <label>Expected memory IDs <textarea aria-label="Expected memory IDs" value={expected} onChange={(e) => setExpected(e.target.value)} rows={3} placeholder="One UUID per line" /></label>
      <label>Max results <input aria-label="Max results" type="number" min={1} max={200} value={maxResults} onChange={(e) => setMaxResults(Number(e.target.value))} /></label>
      <label>Visibility <select aria-label="Visibility" value={visibility} onChange={(e) => setVisibility(e.target.value as 'private' | 'project')}><option value="private">Only me</option><option value="project">Project members</option></select></label>
      {visibility === 'project' && <label>Project ID <input aria-label="Project ID" value={project} onChange={(e) => setProject(e.target.value)} /></label>}
      <button className="btn bp" type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save check'}</button>
    </form>
  </section>;
};

export const Checks: React.FC = () => {
  const toast = useToast();
  const state = useApi(() => retrievalApi.checks());
  const [editing, setEditing] = useState<SavedQuery | 'new' | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (ids?: string[]) => {
    setBusy(true);
    try { const result = await retrievalApi.run(ids); toast(`Checks ran: ${percent(result.summary.recall)} recall.`); state.reload(); }
    catch (error) { toast(errorMessage(error), 'err'); }
    finally { setBusy(false); }
  };
  const remove = async (item: SavedQuery) => {
    if (!window.confirm(`Delete “${item.name}”?`)) return;
    try { await retrievalApi.remove(item.id); toast('Check deleted.'); state.reload(); }
    catch (error) { toast(errorMessage(error), 'err'); }
  };
  if (state.error && !state.data) return <ErrorState error={state.error} onRetry={state.reload} />;
  if (!state.data) return <section className="card"><SkLines lines={5} /></section>;
  const { checks, last } = state.data;
  const latest = new Map(last?.results?.map((item) => [item.query_id, item]) ?? []);
  return <>
    <section className="card">
      <div className="ch"><h2 data-h="3">Retrieval checks</h2><div className="retrieval-actions"><button className="btn bl" type="button" onClick={() => setEditing('new')}>New check</button><button className="btn bp" type="button" disabled={busy || checks.length === 0} onClick={() => run()}>Run all checks</button></div></div>
      <p className="sm muted">Save a query and the memory IDs it should return. Runs use the same Core search pipeline as the playground.</p>
      {last && <div className="stats4 retrieval-stats"><div><b>{percent(last.summary.hit_rate)}</b><div className="hint">Hit rate</div></div><div><b>{percent(last.summary.recall)}</b><div className="hint">Recall</div></div><div><b>{last.summary.failing ?? 0}</b><div className="hint">Failing</div></div><div><b>{duration(last.summary.p50_ms)}</b><div className="hint">Median time</div></div></div>}
    </section>
    {editing && <CheckEditor initial={editing === 'new' ? undefined : editing} close={() => setEditing(null)} saved={() => { setEditing(null); state.reload(); }} />}
    <section className="card" style={{ padding: 0 }}>
      {checks.length === 0 ? <Empty title="No retrieval checks yet">Create a check to compare expected memories with real search results.</Empty> : <div className="scroll"><table className="tbl mid"><thead><tr><th>Check</th><th>Expected</th><th>Recall</th><th>First hit</th><th>Missing</th><th>Actions</th></tr></thead><tbody>
        {checks.map((item) => { const result = latest.get(item.id); const metrics = result?.metrics ?? item.last_result; return <tr key={item.id}><td><b>{item.name}</b><div className="sm muted">{item.request.query}</div>{!item.mine && <div className="hint">Shared by {item.owner}</div>}</td><td>{item.expected.length}</td><td>{metrics ? percent(metrics.recall) : '—'}</td><td>{metrics?.first_rank ? `#${metrics.first_rank}` : '—'}</td><td>{result?.missing.length ?? '—'}</td><td><div className="retrieval-actions"><button className="btn bl sm" type="button" disabled={busy} onClick={() => run([item.id])}>Run</button>{item.mine && <><button className="btn bl sm" type="button" onClick={() => setEditing(item)}>Edit</button><button className="btn bl sm danger" type="button" onClick={() => remove(item)}>Delete</button></>}</div></td></tr>; })}
      </tbody></table></div>}
    </section>
  </>;
};

const Runs: React.FC = () => {
  const state = useApi(() => retrievalApi.checks());
  const [first, setFirst] = useState<string>('');
  const [second, setSecond] = useState<string>('');
  const selected = useApi(async () => first ? retrievalApi.runDetail(first) : null, [first]);
  const compared = useApi(async () => second ? retrievalApi.runDetail(second) : null, [second]);
  if (state.error && !state.data) return <ErrorState error={state.error} onRetry={state.reload} />;
  if (!state.data) return <section className="card"><SkLines lines={5} /></section>;
  const runs = state.data.runs;
  const current = first ? selected.data?.id === first ? selected.data : runs.find((run) => run.id === first) ?? null : state.data.last;
  return <>
    <section className="card"><h2 data-h="3">Run history</h2><p className="sm muted">Compare recall across two runs and inspect which expected memories did not appear.</p>
      {runs.length === 0 ? <Empty title="No runs yet">Run a saved check to start a history.</Empty> : <div className="retrieval-actions">
        <label>Run <select aria-label="Run" value={first || runs[0].id} onChange={(e) => setFirst(e.target.value)}>{runs.map((run) => <option key={run.id} value={run.id}>{fmtRelative(run.started_at)} · {percent(run.summary.recall)}</option>)}</select></label>
        <label>Compare with <select aria-label="Compare with" value={second} onChange={(e) => setSecond(e.target.value)}><option value="">None</option>{runs.filter((run) => run.id !== (first || runs[0].id)).map((run) => <option key={run.id} value={run.id}>{fmtRelative(run.started_at)} · {percent(run.summary.recall)}</option>)}</select></label>
      </div>}
    </section>
    {current && <RunCard run={current} />}
    {compared.data && <RunCard run={compared.data} comparison={current ?? undefined} />}
  </>;
};

const RunCard: React.FC<{ run: CheckRun; comparison?: CheckRun }> = ({ run, comparison }) => <section className="card"><div className="ch"><h2 data-h="3">{fmtRelative(run.started_at)} · {run.trigger}</h2><span className="sm muted">{duration(run.duration_ms)}</span></div>
  <div className="stats4 retrieval-stats"><div><b>{percent(run.summary.recall)}</b><div className="hint">Recall{comparison ? ` · ${Math.round(((run.summary.recall ?? 0) - (comparison.summary.recall ?? 0)) * 100)} points` : ''}</div></div><div><b>{percent(run.summary.precision)}</b><div className="hint">Precision</div></div><div><b>{(run.summary.mrr ?? 0).toFixed(2)}</b><div className="hint">MRR</div></div><div><b>{run.summary.failing ?? 0}</b><div className="hint">Failing</div></div></div>
  {(run.results ?? []).map((item) => <div className="retrieval-result" key={item.query_id}><b>{item.name}</b><div className="sm muted">{item.query}</div><div className="sm">Found {item.metrics.found} of {item.metrics.expected} · first rank {item.metrics.first_rank ?? '—'}</div>{item.missing.map((missing) => <div className="sm err" key={missing.id}>{missing.id}: {missing.detail}</div>)}</div>)}
</section>;

const Health: React.FC<{ days: 1 | 7 | 30; focus?: 'runs' | 'indexing' }> = ({ days, focus = 'runs' }) => {
  const { role } = useApp();
  const state = useApi(() => retrievalApi.health(days), [days]);
  const probe = useApi(() => retrievalApi.probe(), []);
  if (state.error && !state.data) return <ErrorState error={state.error} onRetry={state.reload} />;
  if (!state.data) return <section className="card"><SkLines lines={6} /></section>;
  const health = state.data;
  const max = Math.max(1, ...health.stages?.map((stage) => stage.p50) ?? []);
  return <>
    <div className="alert" role="status">{role === 'admin' ? 'Operational samples from unbound services and your own searches only. Personal agents and other people are excluded before aggregation.' : 'Your playground searches, check runs and agents linked to you are included.'} Historical telemetry covers the dashboard playground, retrieval checks and MCP searches.</div>
    {focus === 'runs' && <section className="card"><div className="ch"><h2 data-h="3">Search runs · last {days} {days === 1 ? 'day' : 'days'}</h2><button className="btn bl" type="button" onClick={state.reload}>Refresh</button></div>
      <div className="stats4 retrieval-stats"><div><b>{health.runs}</b><div className="hint">Runs sampled</div></div><div><b>{duration(health.latency?.p50)}</b><div className="hint">Median latency</div></div><div><b>{duration(health.latency?.p95)}</b><div className="hint">P95 latency</div></div><div><b>{percent(health.empty_share)}</b><div className="hint">No results</div></div></div>
      <div className="sm muted">Average candidates {health.avg?.matched?.toFixed(1) ?? '—'} · delivered {health.avg?.returned?.toFixed(1) ?? '—'} · vector {percent(health.vector_share)}</div>
    </section>}
    {focus === 'indexing' && <section className="card"><div className="ch"><h2 data-h="3">Indexing &amp; reranker</h2><button className="btn bl" type="button" onClick={state.reload}>Refresh</button></div><p className="sm muted">Operational timings and sources within the permitted sample.</p></section>}
    <div className="grid-2-1"><section className="card"><h2 data-h="3">Pipeline stages</h2>{health.stages?.length ? health.stages.map((stage) => <div className="retrieval-stage" key={stage.name}><span>{stage.name}</span><div className="retrieval-track"><i style={{ width: `${Math.max(2, 100 * stage.p50 / max)}%` }} /></div><b>{duration(stage.p50)}</b></div>) : <p className="sm muted">No stage timings in this period.</p>}</section>
      <section className="card"><h2 data-h="3">Sources & reranker</h2><div className="sm">{Object.entries(health.sources ?? {}).map(([name, count]) => <div key={name}>{name}: {count}</div>)}</div><div className="sm" style={{ marginTop: 12 }}>{Object.entries(health.rerank ?? {}).map(([name, count]) => <div key={name}>Rerank {name}: {count}</div>)}</div><div className="sm muted" style={{ marginTop: 12 }}>Current service probe: {probe.error ? 'unavailable' : probe.loading ? 'checking…' : probe.data ? 'available' : 'unknown'}</div></section></div>
    <section className="card"><h2 data-h="3">Where candidates are cut</h2>{Object.entries(health.cut ?? {}).map(([name, fraction]) => <div className="retrieval-stage" key={name}><span>{name}</span><div className="retrieval-track"><i style={{ width: `${Math.min(100, fraction * 100)}%` }} /></div><b>{percent(fraction)}</b></div>)}</section>
  </>;
};

export const Jobs: React.FC<{ days: 1 | 7 | 30; initialStatus?: string }> = ({ days, initialStatus = '' }) => {
  const toast = useToast();
  const [status, setStatus] = useState(initialStatus);
  const [kind, setKind] = useState('');
  const [correlation, setCorrelation] = useState('');
  const state = useApi(() => retrievalApi.operations(days, status, kind, correlation), [days, status, kind, correlation], 15000);
  const retry = async (job: JobRow) => {
    try { await retrievalApi.retry(job.id); toast('Check rerun started.'); state.reload(); }
    catch (error) { toast(errorMessage(error), 'err'); }
  };
  if (state.error && !state.data) return <ErrorState error={state.error} onRetry={state.reload} />;
  if (!state.data) return <section className="card"><SkLines lines={6} /></section>;
  const dailyMax = Math.max(1, ...state.data.by_day.map((day) => day.ok + day.failed + day.running));
  return <>
    <section className="card" aria-label="Daily job outcomes">
      <h2 data-h="3">Daily job outcomes</h2>
      {state.data.by_day.length ? state.data.by_day.map((day) => <div className="retrieval-stage" key={day.date}>
        <span>{day.date}</span><div className="retrieval-track"><i style={{ width: `${100 * (day.ok + day.failed + day.running) / dailyMax}%` }} /></div>
        <b>{day.ok} done · {day.failed} failed · {day.running} running</b>
      </div>) : <p className="sm muted">No jobs in this period.</p>}
    </section>
    {state.data.kinds.length > 0 && <div className="kgrid" aria-label="Job kinds">
      {state.data.kinds.map((item) => <button key={item.kind} type="button" className={`card kcard opk ${kind === item.kind ? 'on' : ''}`}
        aria-pressed={kind === item.kind} onClick={() => setKind(kind === item.kind ? '' : item.kind)}>
        <div className="sm b6">{item.label}</div>
        <div className="statv">{item.ok + item.failed + item.running}</div>
        <div className="hint">{item.failed > 0 ? `${item.failed} failed · ` : ''}{item.avg_ms == null ? '' : `avg ${duration(item.avg_ms)}`}</div>
      </button>)}
    </div>}
    <section className="card"><div className="ch"><h2 data-h="3">Background jobs</h2><span className="sm muted">{state.data.scope === 'service_and_own' ? 'Unbound services and your own jobs' : 'Your jobs'} · refreshes every 15 s</span></div>
      <p className="sm muted">Currently records retrieval check runs. Other producers will appear when connected to the Core job record.</p>
      <div className="retrieval-actions"><label>Status <select aria-label="Job status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Any</option><option value="running">Running</option><option value="ok">Done</option><option value="failed">Failed</option></select></label><label>Kind <select aria-label="Job kind" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All</option>{state.data.kinds.map((item) => <option key={item.kind} value={item.kind}>{item.label}</option>)}</select></label>{correlation && <button className="btn bl sm" type="button" onClick={() => setCorrelation('')}>Clear run filter</button>}</div>
      {state.data.items.length === 0 ? <Empty title="No jobs in this period">Run a check to see its outcome here.</Empty> : <div className="scroll"><table className="tbl mid"><thead><tr><th>Job</th><th>Status</th><th>Trigger</th><th>Duration</th><th>Attempts</th><th>Correlation</th><th>Started</th><th>Action</th></tr></thead><tbody>{state.data.items.map((job) => <tr key={job.id}><td><b>{job.label}</b><div className="hint">{jobDetail(job) || job.kind}</div>{job.error && <div className="sm err">{job.error}</div>}</td><td><span className={`lbl ${job.status === 'failed' ? 'red' : job.status === 'ok' ? 'grn' : 'blue'}`}>{job.stale ? 'stuck' : job.status}</span></td><td>{job.trigger}</td><td>{job.duration_ms == null ? '—' : duration(job.duration_ms)}</td><td>{job.attempts}</td><td><button className="link-btn sm mono" type="button" onClick={() => setCorrelation(job.correlation_id)} title="Filter to this run">{job.correlation_id.slice(0, 8)}</button></td><td>{fmtRelative(job.started_at)}</td><td>{job.retryable && <button className="btn bl sm" type="button" onClick={() => retry(job)}>Retry</button>}</td></tr>)}</tbody></table></div>}
    </section>
  </>;
};

/** Saved checks and operations, visually adapted from the redesign's Quality and RetrievalOps screens. */
const RetrievalOps: React.FC<{ route: HashRoute }> = ({ route }) => {
  const { role } = useApp();
  const requested = route.params.get('view') ?? (role === 'admin' ? 'runs' : 'checks');
  const tab: Tab = tabs.includes(requested as Tab) ? requested as Tab : role === 'admin' ? 'runs' : 'checks';
  const days = DAYS.includes(Number(route.params.get('days')) as 1 | 7 | 30) ? Number(route.params.get('days')) as 1 | 7 | 30 : 7;
  const [checkView, setCheckView] = useState<'checks' | 'runs'>('checks');
  const checkState = useApi(() => retrievalApi.checks(), []);
  const failed = useApi(() => role === 'admin' ? retrievalApi.operations(days, 'failed') : Promise.resolve(null), [role, days]);
  const move = (view: Tab, period = days) => {
    const params = new URLSearchParams();
    if (view !== (role === 'admin' ? 'runs' : 'checks')) params.set('view', view);
    if (period !== 7) params.set('days', String(period));
    navigate('/quality', params, { replace: true });
  };
  return <><PageHeader title={role === 'admin' ? 'Retrieval health & operations' : 'Retrieval checks'}
    description={role === 'admin'
      ? 'How search works across the permitted tenant operations: stage timings, reranker behavior and background jobs. Personal sessions are excluded before aggregation.'
      : 'Check which memories search returns, compare runs and inspect your own search health.'}
    actions={<Seg label="Period" value={String(days)} onChange={(value) => move(tab, Number(value) as 1 | 7 | 30)} options={[{ value: '1', label: '24 h' }, { value: '7', label: '7 d' }, { value: '30', label: '30 d' }]} />}
    tabs={<Tabs label="Retrieval operations" value={tab} onChange={(value) => move(value as Tab)} tabs={role === 'admin'
      ? [{ value: 'runs', label: 'Search runs' }, { value: 'checks', label: 'Org checks', count: checkState.data?.checks.length ?? null },
        { value: 'indexing', label: 'Indexing & reranker' }, { value: 'playground', label: 'Search playground' },
        { value: 'jobs', label: 'Background jobs' }, { value: 'errors', label: 'Errors', count: failed.data?.items.length ?? null }]
      : [{ value: 'checks', label: 'Checks' }, { value: 'runs', label: 'Runs & compare' }, { value: 'health', label: 'My search health' }, { value: 'jobs', label: 'Background jobs' }]} />}
  />
    {tab === 'playground' ? <EmbedContext.Provider value={{ showTitle: false }}><Search route={route} /></EmbedContext.Provider> :
      <div className="body retrieval-ops">{tab === 'checks' && role === 'admin' ? <>
        <Seg label="Org checks" value={checkView} onChange={(value) => setCheckView(value as 'checks' | 'runs')} options={[{ value: 'checks', label: 'Checks' }, { value: 'runs', label: 'Runs & compare' }]} />
        {checkView === 'checks' ? <Checks /> : <Runs />}
      </> : tab === 'checks' ? <Checks /> : tab === 'runs' && role === 'user' ? <Runs />
        : tab === 'runs' || tab === 'health' || tab === 'indexing' ? <Health days={days} focus={tab === 'indexing' ? 'indexing' : 'runs'} />
          : <Jobs key={tab} days={days} initialStatus={tab === 'errors' ? 'failed' : ''} />}</div>}
  </>;
};

export default RetrievalOps;
