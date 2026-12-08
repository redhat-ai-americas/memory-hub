import { reply, type BffFixture, type Role } from './fixtures';

const now = '2026-12-02T12:00:00Z';
const checks = [
  { id: 'endpoint', title: 'Public endpoints', status: 'pass', explanation: 'Public endpoints are configured.' },
  { id: 'auth', title: 'Authentication service', status: 'pass', explanation: 'The service answered.' },
  { id: 'identity', title: 'Agent identity', status: 'pass', explanation: 'An agent is linked.' },
  { id: 'projects', title: 'Project access', status: 'pass', explanation: 'Project access exists.' },
  { id: 'host_tools', title: 'Host tool discovery', status: 'not_run', explanation: 'This check must run on the agent host.' },
  { id: 'host_recall', title: 'Cross-session recall', status: 'not_run', explanation: 'This check must run on the agent host.' },
].map((check) => ({ ...check, category: null, category_label: null, code: check.id, next_action: null, source: 'dashboard', duration_ms: null }));

export default (role: Role): BffFixture => {
  const results: unknown[] = [];
  return {
    routes: [
      ['GET', /^\/api\/connect$/],
      ['GET', /^\/api\/verify$/],
      ['POST', /^\/api\/verify\/run$/],
    ],
    respond: (_role, method, path) => {
      if (role === 'admin') return reply(403, { detail: 'Connection checks are personal' });
      if (path === '/api/connect') return { mcp_url: 'https://mcp.memory.test/mcp/',
        auth_url: 'https://auth.memory.test', tenant: 'lumen-eng',
        agents: ['claude-code-mchen'], projects: ['atlas-planner'],
        formats: [
          { value: 'claude-code', label: 'Claude Code', host_checks_available: false },
          { value: 'agents-md', label: 'AGENTS.md host', host_checks_available: false },
          { value: 'system-prompt', label: 'System prompt', host_checks_available: false },
        ] };
      if (method === 'GET') return { schema: 'memoryhub.verify/v1', checks: checks.map(({ id, title }) => ({ id, title })),
        categories: [], host_command: null, results };
      const result = { id: `check-${results.length + 1}`, created_at: now, source: 'dashboard',
        checks, summary: { pass: 4, warn: 0, fail: 0, not_run: 2, state: 'partial' } };
      results.unshift(result);
      return result;
    },
  };
};
