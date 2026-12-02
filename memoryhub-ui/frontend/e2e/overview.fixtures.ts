import type { BffFixture, Role } from './fixtures';

export default (role: Role): BffFixture => ({
  routes: [['GET', /^\/api\/overview$/], ['GET', /^\/api\/search\/health$/]],
  respond: (_viewer, _method, path, url) => {
    if (path === '/api/search/health') return {
      embedding: { configured: true, available: true, error: null },
      reranker: { configured: false, available: false, error: null }, retrieval: 'vector',
    };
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
