import type { BffFixture, Role } from './fixtures';

export default (role: Role): BffFixture => ({
  routes: [
    ['GET', /^\/api\/overview$/], ['GET', /^\/api\/operations\/component-health$/],
    ['GET', /^\/api\/admin\/quota-usage$/],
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
    if (path === '/api/admin/quota-usage') return { used: 12, limit: 20, remaining: 8 };
    const days = Number(url.searchParams.get('days') ?? 7);
    const period = url.searchParams.get('period') ?? `${days}d`;
    return {
      range_days: days, activity_period: period, activity_bucket_seconds: period === '1h' ? 60 : period === '12h' || period === '1d' ? 3600 : 86400,
      visibility: role === 'admin' ? 'service_and_self' : 'own',
      memories: { current: 4, new_7d: 2, previous_7d: 1 },
      scopes: [{ scope: 'project', count: 4 }],
      categories: [
        { name: 'robotics', memory_count: 3 },
        { name: 'operations', memory_count: 2 },
        { name: 'planning', memory_count: 1 },
        { name: 'product', memory_count: 1 },
        { name: 'quality', memory_count: 1 },
        { name: 'safety', memory_count: 1 },
        { name: 'support', memory_count: 1 },
        { name: 'testing', memory_count: 1 },
      ],
      category_assignments_total: 13,
      category_names_total: 10,
      activity: [{ date: '2026-11-17T00:00:00Z', writes: 2, searches: 1 }, { date: '2026-11-18T00:00:00Z', writes: 1, searches: 2 }],
      searches: { last_24h: role === 'admin' ? 1 : 2 },
      agent_usage: role === 'admin' ? { days: 30, served: 10, used: 4, skipped: 4, full: 2, use_rate: 0.5, memories_served: 3 } : { days: 30, served: 10, used: 0, skipped: 6, full: 4, use_rate: 0, memories_served: 3 },
      service_identities: role === 'admin' ? 3 : null,
      my_agents: role === 'user' ? 2 : null,
      policy_blocks_7d: role === 'admin' ? 2 : null,
      actor_activity: role === 'admin' ? [{ actor: 'curator-service', kind: 'service', writes: 2, searches: 1 }] : [],
      recent: role === 'admin' ? [{ id: 1, timestamp: '2026-11-18T12:00:00Z', event_type: 'memory.search', actor_id: 'curator-service', scope: 'project', memory_id: null, decision: 'allowed' }] :
        [{ id: 2, timestamp: '2026-11-18T12:00:00Z', event_type: 'memory.read', actor_id: 'my-agent', scope: 'project', memory_id: '11111111-1111-4111-8111-111111111111', decision: 'allowed' },
         { id: 3, timestamp: '2026-11-18T11:00:00Z', event_type: 'memory.read', actor_id: 'my-agent', scope: 'user', memory_id: null, decision: 'denied' }],
    };
  },
});
