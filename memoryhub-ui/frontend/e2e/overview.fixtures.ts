import type { BffFixture, Role } from './fixtures';

export default (role: Role): BffFixture => ({
  routes: [
    ['GET', /^\/api\/overview$/], ['GET', /^\/api\/operations\/component-health$/],
    ['GET', /^\/api\/me\/requests$/], ['GET', /^\/api\/review$/],
    ['GET', /^\/api\/admin\/quota-usage$/], ['GET', /^\/api\/search\/health$/],
  ],
  respond: (_viewer, _method, path, url) => {
    if (path === '/api/operations/component-health') return { items: [
      { key: 'database', name: 'Dashboard database', status: 'healthy', detail: null, latency_ms: 2 },
      { key: 'mcp', name: 'MCP', status: 'down', detail: null, latency_ms: 3 },
      { key: 'auth', name: 'Auth service', status: 'healthy', detail: null, latency_ms: 2 },
      { key: 'embedding', name: 'Embedding', status: 'healthy', detail: null, latency_ms: 5 },
      { key: 'reranker', name: 'Reranker', status: 'not_configured', detail: null, latency_ms: null },
      { key: 'jobs', name: 'Background jobs', status: 'idle', detail: 'No visible jobs', latency_ms: null },
    ] };
    if (path === '/api/me/requests') return { counts: { open: 2, decided: 1, withdrawn: 0 }, items: [] };
    if (path === '/api/review') return { counts: { promotion: 1, project_access: 2, contradiction: 1 }, items: [], total: 4 };
    if (path === '/api/admin/quota-usage') return { used: 12, limit: 20, remaining: 8 };
    if (path === '/api/search/health') return { runs: 3, avg: { tokens: 420 } };
    const days = Number(url.searchParams.get('days') ?? 7);
    return {
      range_days: days, visibility: role === 'admin' ? 'service_and_self' : 'own',
      memories: { current: 4, new_7d: 2, previous_7d: 1 },
      scopes: [{ scope: 'project', count: 4 }],
      categories: [{ name: 'robotics', memory_count: 3 }],
      activity: [{ date: '2026-11-17', writes: 2, searches: 1 }, { date: '2026-11-18', writes: 1, searches: 2 }],
      searches: { last_24h: role === 'admin' ? 1 : 2 },
      agent_usage: role === 'admin' ? null : { days: 30, served: 10, used: 0, skipped: 6, full: 4, use_rate: 0, memories_served: 3 },
    };
  },
});
