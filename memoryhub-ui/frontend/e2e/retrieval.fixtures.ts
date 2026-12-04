import type { BffFixture, Role } from './fixtures';
import { searchHealth } from './search.fixtures';

const now = new Date().toISOString();
const memory = '11111111-1111-4111-8111-111111111111';
const checkId = '22222222-2222-4222-8222-222222222222';
const runId = '33333333-3333-4333-8333-333333333333';
const jobId = '44444444-4444-4444-8444-444444444444';

export function createRetrievalMock(_role: Role): BffFixture & { state: { checks: any[]; runs: any[]; jobs: any[]; called: string[] } } {
  const state = {
    checks: [{ id: checkId, owner: 'mchen', name: 'Beacon ranking', request: { query: 'beacon', max_results: 10, mode: 'index' }, expected: [memory], visibility: 'private', project: null, created_at: now, updated_at: now, last_result: null, mine: true, is_check: true }],
    runs: [] as any[],
    jobs: [] as any[],
    called: [] as string[],
  };
  const fixture: BffFixture = {
    routes: [
      ['GET', /^\/api\/saved-queries$/], ['POST', /^\/api\/saved-queries$/],
      ['PATCH', /^\/api\/saved-queries\/[^/]+$/], ['DELETE', /^\/api\/saved-queries\/[^/]+$/],
      ['GET', /^\/api\/checks$/], ['POST', /^\/api\/checks\/run$/],
      ['GET', /^\/api\/checks\/runs\/[^/]+$/],
      ['GET', /^\/api\/search\/health$/], ['GET', /^\/api\/operations$/],
      ['POST', /^\/api\/operations\/[^/]+\/retry$/],
    ],
    respond: (role, method, path, url, body) => {
      state.called.push(`${method} ${path}${url.search}`);
      if (path === '/api/saved-queries') {
        if (method === 'GET') return { items: state.checks, checks: state.checks.length };
        const id = `new-${state.checks.length}`;
        state.checks.push({ ...body as object, id, owner: 'mchen', mine: true, is_check: true, created_at: now, updated_at: now, last_result: null });
        return { id };
      }
      if (path.startsWith('/api/saved-queries/')) {
        const id = path.split('/').at(-1);
        if (method === 'DELETE') { state.checks = state.checks.filter((item) => item.id !== id); return null; }
        state.checks = state.checks.map((item) => item.id === id ? { ...item, ...body as object } : item);
        return { ok: true };
      }
      if (path === '/api/checks') return { checks: state.checks, queries: [], last: state.runs[0] ?? null, runs: state.runs };
      if (path === '/api/checks/run') {
        const selected = url.searchParams.getAll('ids');
        const checks = state.checks.filter((item) => selected.length === 0 || selected.includes(item.id));
        const good = state.runs.length === 0;
        const results = checks.map((item) => ({ query_id: item.id, name: item.name, query: item.request.query, returned: good ? [memory] : [], metrics: { expected: 1, found: good ? 1 : 0, hit: good, recall: good ? 1 : 0, precision: good ? 1 : 0, mrr: good ? 1 : 0, first_rank: good ? 1 : null }, missing: good ? [] : [{ id: memory, found: false, stage: 'limit', detail: 'Outside the result limit' }], total_ms: 20, funnel: [] }));
        const run = { id: state.runs.length ? `again-${runId}` : runId, started_at: now, duration_ms: 20, trigger: 'manual', summary: { checks: checks.length, recall: good ? 1 : 0, precision: good ? 1 : 0, hit_rate: good ? 1 : 0, mrr: good ? 1 : 0, p50_ms: 20, failing: good ? 0 : checks.length }, results };
        state.runs.unshift(run);
        state.jobs.unshift({ id: `job-${state.jobs.length}`, owner: 'mchen', kind: 'retrieval_checks', label: 'Retrieval checks', status: 'ok', trigger: 'manual', started_at: now, finished_at: now, duration_ms: 20, attempts: 1, correlation_id: jobId, retry_of: null, error: null, retryable: false, stale: false, detail: { check_ids: checks.map((item) => item.id) } });
        return run;
      }
      if (path.startsWith('/api/checks/runs/')) return state.runs.find((run) => run.id === path.split('/').at(-1));
      if (path === '/api/search/health') {
        if (!url.searchParams.has('days')) return searchHealth();
        return { days: Number(url.searchParams.get('days')), scope: role === 'admin' ? 'service_and_own' : 'own', runs: role === 'admin' ? 2 : 3, latency: { p50: 35, p95: 80 }, avg: { matched: 10, returned: 5, tokens: 200 }, empty_share: 0.1, vector_share: 0.8, stages: [{ name: 'retrieval', p50: 25 }, { name: 'recheck', p50: 4 }], stages_p95: [], cut: { filters: 0.2, limit: 0.1 }, sources: { playground: 2, check: 1 }, rerank: { on: 2, off: 1 }, by_day: [{ date: now.slice(0, 10), runs: 3 }] };
      }
      if (path === '/api/operations') {
        const status = url.searchParams.get('status');
        const correlation = url.searchParams.get('correlation_id');
        const kind = url.searchParams.get('kind');
        const visible = state.jobs.filter((job) => (!status || job.status === status) && (!kind || job.kind === kind)
          && (!correlation || job.correlation_id === correlation));
        return { items: visible, kinds: [{ kind: 'retrieval_checks', label: 'Retrieval checks', ok: state.jobs.length, failed: 0, running: 0, avg_ms: 20, p95_ms: 20 }],
          by_day: visible.length ? [{ date: now.slice(0, 10), ok: visible.filter((job) => job.status === 'ok').length,
            failed: visible.filter((job) => job.status === 'failed').length, running: visible.filter((job) => job.status === 'running').length }] : [],
          days: Number(url.searchParams.get('days')), scope: role === 'admin' ? 'service_and_own' : 'own' };
      }
      if (path.endsWith('/retry')) return { ok: true };
      return { detail: 'Not Found' };
    },
  };
  return { ...fixture, state };
}

export default createRetrievalMock;
