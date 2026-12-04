/**
 * Audit & forensics mock (#732), shaped like memoryhub-ui/backend/src/
 * admin_audit_adapter.py. Platform admins only (403 for users). The server
 * already leaves out people, their personal memories and their own agents, so
 * this tenant log holds only service identities (ingest-bot, indexer) and the
 * Admin's own settings change. `/api/admin/audit` filters by days, event_type
 * (repeated), decision, actor, scope and memory_id, sorts, and pages by cursor.
 */
import { reply, type BffFixture, type Role } from './fixtures';

const NOW = Date.now();
const at = (minutes: number) => new Date(NOW - minutes * 60_000).toISOString();
export const SHARED = '33333333-3333-4333-8333-333333333333';
export const ORG = '44444444-4444-4444-8444-444444444444';
const LABEL: Record<string, string> = {
  'memory.write': 'Write',
  'memory.read': 'Read',
  'memory.served': 'Served by search',
  'session.registered': 'Session registered',
  'settings.tenant_changed': 'Tenant settings changed',
};

type Event = {
  id: number;
  timestamp: string;
  event_type: string;
  operation: string;
  actor_id: string;
  driver_id: string;
  scope: string;
  owner_id: string | null;
  memory_id: string | null;
  decision: 'allowed' | 'denied';
  metadata: Record<string, unknown>;
};
const ev = (id: number, minutes: number, type: string, actor: string, extra: Partial<Event> = {}): Event => ({
  id,
  timestamp: at(minutes),
  event_type: type,
  operation: LABEL[type] ?? type,
  actor_id: actor,
  driver_id: actor,
  scope: 'project',
  owner_id: null,
  memory_id: SHARED,
  decision: 'allowed',
  metadata: {},
  ...extra,
});

export const QUERY_1 = 'q-0001';
export const QUERY_2 = 'q-0002';

/** Newest first; 70 events across 3 days so the log needs a second page of 50. */
export const LOG: Event[] = [
  ev(1070, 5, 'settings.tenant_changed', 'admin', { scope: 'tenant', owner_id: 'admin', memory_id: null, metadata: { changed: ['retrieval.max_results'] } }),
  ev(1069, 20, 'memory.write', 'indexer', { decision: 'denied', memory_id: null, metadata: { blocked_by: 'curation', rule: 'secrets_scan' } }),
  ev(1068, 30, 'memory.served', 'indexer', { metadata: { query_id: QUERY_2, rank: 1, delivery: 'stub' } }),
  ev(1067, 45, 'memory.read', 'indexer', { owner_id: 'ingest-bot' }),
  ev(1066, 50, 'memory.served', 'indexer', { scope: 'organizational', memory_id: ORG, metadata: { query_id: QUERY_1, rank: 2, delivery: 'full' } }),
  ev(1065, 50, 'memory.served', 'indexer', { metadata: { query_id: QUERY_1, rank: 1, delivery: 'stub' } }),
  ev(1064, 55, 'session.registered', 'indexer', { scope: 'session', memory_id: null, metadata: { session_id: 's-1', auth_method: 'api_key' } }),
  ...Array.from({ length: 63 }, (_, i) =>
    ev(1063 - i, 70 + i * 60, i % 7 === 0 ? 'memory.write' : 'memory.read', i % 2 ? 'ingest-bot' : 'indexer', {
      scope: i % 3 ? 'project' : 'organizational',
      owner_id: 'ingest-bot',
      decision: i % 9 === 0 ? 'denied' : 'allowed',
    }),
  ),
];

const enc = (i: number) => btoa(`cursor|${i}`);
const dec = (c: string) => Number(atob(c).split('|')[1]);

export function createAdminAuditMock({ retentionDays = 365 }: { retentionDays?: number } = {}) {
  /** Every /api/admin/audit query string, for specs to assert. */
  const queries: URLSearchParams[] = [];
  const fixture: BffFixture = {
    routes: [
      ['GET', /^\/api\/admin\/audit$/],
      ['GET', /^\/api\/admin\/audit\/actors$/],
      ['GET', /^\/api\/admin\/audit\/forensics$/],
    ],
    respond: (role: Role, _method, path, url) => {
      if (role !== 'admin') return reply(403, { detail: 'Audit & forensics is for platform admins' });
      const q = new URL(url).searchParams;
      if (path === '/api/admin/audit/actors') return { items: [{ id: 'indexer' }, { id: 'ingest-bot' }] };
      if (path === '/api/admin/audit/forensics') {
        const actor = q.get('actor');
        if (actor !== 'indexer') return reply(404, { detail: 'No service identity with that name' });
        const memory = (id: string, scope: string, stub: string) => ({ id, scope, version: 1, stub, deleted: false });
        const withMemory = (e: Event) => ({ ...e, memory: e.memory_id === ORG ? memory(ORG, 'organizational', 'Use the staging cluster for load tests') : memory(SHARED, 'project', 'Atlas deploys on Fridays') });
        const byId = (id: number) => LOG.find((e) => e.id === id)!;
        return {
          actor,
          from: q.get('from'),
          to: q.get('to'),
          truncated: false,
          sessions: [{ session_id: 's-1', at: at(55) }],
          calls: [
            { query_id: QUERY_1, at: at(50), session_id: 's-1', served: [withMemory(byId(1065)), withMemory(byId(1066))] },
            { query_id: QUERY_2, at: at(30), session_id: 's-1', served: [withMemory(byId(1068))] },
          ],
          reads: [withMemory(byId(1067))],
          events: [{ ...byId(1069), memory: null }],
        };
      }
      queries.push(q);
      const days = Math.min(Number(q.get('days') ?? 7), retentionDays);
      const types = q.getAll('event_type');
      const since = NOW - days * 86_400_000;
      let rows = LOG.filter(
        (e) =>
          Date.parse(e.timestamp) >= since &&
          (!types.length || types.includes(e.event_type)) &&
          (!q.get('decision') || e.decision === q.get('decision')) &&
          (!q.get('actor') || e.actor_id === q.get('actor')) &&
          (!q.get('scope') || e.scope === q.get('scope')) &&
          (!q.get('memory_id') || e.memory_id === q.get('memory_id')),
      );
      if (q.get('sort') === 'oldest') rows = [...rows].reverse();
      const perPage = Number(q.get('per_page') ?? 50);
      const start = q.get('cursor') ? dec(q.get('cursor')!) : 0;
      const items = rows.slice(start, start + perPage);
      return {
        items,
        next_cursor: start + perPage < rows.length ? enc(start + perPage) : null,
        total: rows.length,
        total_capped: false,
        days,
        retention_days: retentionDays,
        sort: q.get('sort') ?? 'newest',
        per_page: perPage,
        scopes: ['organizational', 'project'],
      };
    },
  };
  return { fixture, queries };
}

export default function adminAuditFixture(): BffFixture {
  return createAdminAuditMock().fixture;
}
