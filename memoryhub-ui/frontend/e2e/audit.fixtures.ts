/**
 * Audit mock for My activity (#718), shaped like memoryhub-ui/backend/src/
 * audit_adapter.py (#758, #766): the event catalogue for every role, and the
 * person's own activity and readers for users only (403 for admins, who never
 * see one person's activity). `/api/audit` filters by `days`, `event_type`
 * (repeated), `decision` and pages; the tenant's retention caps `days`.
 */
import { reply, type BffFixture, type Role } from './fixtures';

/** A slice of memoryhub_core.models.audit_events, same names, labels and domains. */
export const CATALOGUE = [
  ['memory.write', 'memory', 'Memories', 'Write', 'memory_owner'],
  ['memory.update', 'memory', 'Memories', 'Update', 'memory_owner'],
  ['memory.read', 'memory', 'Memories', 'Read', 'memory_owner'],
  ['memory.search', 'memory', 'Memories', 'Search', 'actor'],
  ['memory.served', 'memory', 'Memories', 'Served by search', 'memory_owner'],
  ['memory.contradiction_reported', 'memory', 'Memories', 'Contradiction report', 'memory_owner'],
  ['session.registered', 'session', 'Sessions', 'Session registered', 'actor'],
  ['admin.quarantine', 'admin', 'Moderation', 'Memory quarantined', 'memory_owner'],
  ['project.member_added', 'project', 'Projects', 'Member added', 'actor'],
  ['request.created', 'request', 'Requests', 'Request submitted', 'requester'],
  ['request.decided', 'request', 'Requests', 'Request decided', 'requester'],
  ['identity.key_revoked', 'identity', 'Agents & keys', 'API key revoked', 'agent_person'],
  ['settings.preferences_changed', 'settings', 'Settings', 'Preferences changed', 'actor'],
  ['settings.tenant_changed', 'settings', 'Settings', 'Tenant settings changed', 'actor'],
].map(([name, domain, domain_label, label, owner]) => ({ name, domain, domain_label, label, owner }));

const LABEL = Object.fromEntries(CATALOGUE.map((t) => [t.name, t.label]));
const NOW = Date.now();
const at = (hours: number) => new Date(NOW - hours * 3_600_000).toISOString();
export const MEMORY = '11111111-1111-4111-8111-111111111111';

type Event = {
  id: number;
  timestamp: string;
  event_type: string;
  operation: string;
  actor_id: string;
  driver_id: string;
  actor_type: string | null;
  scope: string;
  owner_id: string | null;
  memory_id: string | null;
  memory_stub: string | null;
  memory_version: number | null;
  decision: 'allowed' | 'denied';
  metadata: Record<string, unknown>;
};

const event = (id: number, hours: number, type: string, actor: string, extra: Partial<Event> = {}): Event => ({
  id,
  timestamp: at(hours),
  event_type: type,
  operation: LABEL[type] ?? type,
  actor_id: actor,
  driver_id: actor,
  actor_type: null,
  scope: 'user',
  owner_id: 'mchen',
  memory_id: null,
  memory_stub: null,
  memory_version: null,
  decision: 'allowed',
  metadata: {},
  ...extra,
});

/** mchen's activity: theirs, their agent's, and others' on mchen's requests and memories. */
export const MY_EVENTS: Event[] = [
  event(140, 1, 'memory.write', 'mchen-agent', { memory_id: MEMORY, memory_stub: 'Gripper torque limit is 11.5 N·m', memory_version: 1 }),
  event(139, 2, 'memory.write', 'mchen-agent', { decision: 'denied', metadata: { blocked_by: 'user_preferences', rule: 'never_store', person: 'mchen' } }),
  event(138, 3, 'request.decided', 'dosei', { scope: 'user', metadata: { request_id: 'a0000000-0000-4000-8000-000000000004', kind: 'restore', outcome: 'rejected' } }),
  event(137, 5, 'memory.contradiction_reported', 'jlee', { scope: 'project', owner_id: 'mchen-agent', memory_id: MEMORY, memory_stub: 'Gripper torque limit is 11.5 N·m' }),
  event(136, 6, 'settings.preferences_changed', 'mchen', { metadata: { origin: 'dashboard', changed: ['write.default_weight'] } }),
  event(135, 30, 'memory.write', 'mchen-agent', { decision: 'denied', metadata: { blocked_by: 'curation', rule: 'secrets_scan' } }),
  // Older reads by mchen-agent, enough to need a second page.
  ...Array.from({ length: 30 }, (_, i) =>
    event(100 + i, 40 + i * 4, 'memory.read', 'mchen-agent', { scope: 'project', memory_id: MEMORY, memory_stub: 'Gripper torque limit is 11.5 N·m' }),
  ),
  event(99, 24 * 60, 'memory.write', 'mchen', { metadata: { origin: 'dashboard' }, memory_id: MEMORY, memory_stub: 'Gripper torque limit is 11.5 N·m' }),
];

export const MY_READS = {
  summary: { reads_by_others: 7, personal_by_others: 1, admin_without_workflow: 0, incident_grants: 0 },
  days: 30,
  who: 'others',
  identities: ['mchen', 'mchen-agent'],
  total: 8,
  readers: [
    { actor_id: 'jlee-agent', driver_id: 'jlee-agent', count: 6, denied: 1, last: at(4), kinds: ['read'], memories: 2, yours: false, via_dashboard: false, reason: null, reason_kind: null },
    { actor_id: 'dosei', driver_id: 'dosei', count: 1, denied: 0, last: at(3), kinds: ['read'], memories: 1, yours: false, via_dashboard: true, reason: null, reason_kind: null },
  ],
  top_memories: [{ id: MEMORY, stub: 'Gripper torque limit is 11.5 N·m', scope: 'project', count: 6 }],
  events: [
    { id: 201, timestamp: at(3), event_type: 'memory.read', actor_id: 'dosei', driver_id: 'dosei', decision: 'allowed', memory_id: MEMORY, memory_stub: 'Gripper torque limit is 11.5 N·m', yours: false, break_glass: false },
    { id: 200, timestamp: at(4), event_type: 'memory.read', actor_id: 'jlee-agent', driver_id: 'jlee-agent', decision: 'denied', memory_id: MEMORY, memory_stub: 'Memory not available', yours: false, break_glass: false },
  ],
};

const FORBIDDEN = reply(403, { detail: 'Per-person activity is not shown to admins' });

export function createAuditMock({ retentionDays = 365, incidentRead = false }: { retentionDays?: number; incidentRead?: boolean } = {}) {
  /** Every /api/audit query string, for specs to assert what the page asked for. */
  const queries: URLSearchParams[] = [];
  const fixture: BffFixture = {
    routes: [
      ['GET', /^\/api\/audit\/event-types$/],
      ['GET', /^\/api\/audit$/],
      ['GET', /^\/api\/me\/reads$/],
    ],
    respond: (role: Role, _method, path, url) => {
      if (path === '/api/audit/event-types') return { items: CATALOGUE };
      if (role !== 'user') return FORBIDDEN;
      const q = new URL(url).searchParams;
      if (path === '/api/me/reads') return {
        ...MY_READS, days: Number(q.get('days') ?? 30), who: q.get('who') ?? 'others',
        events: incidentRead ? [...MY_READS.events, { ...MY_READS.events[0], id: 202, break_glass: true }] : MY_READS.events,
      };
      queries.push(q);
      const days = Math.min(Number(q.get('days') ?? 30), retentionDays);
      const types = q.getAll('event_type');
      const decision = q.get('decision');
      const since = NOW - days * 86_400_000;
      const inWindow = MY_EVENTS.filter((e) => Date.parse(e.timestamp) >= since);
      const rows = inWindow.filter((e) => (!types.length || types.includes(e.event_type)) && (!decision || e.decision === decision));
      const page = Number(q.get('page') ?? 1);
      const perPage = Number(q.get('per_page') ?? 50);
      const eventTypes = [...new Set(inWindow.map((e) => e.event_type))].sort();
      const byActor = new Map<string, { count: number; last: string }>();
      rows.forEach((e) => {
        const found = byActor.get(e.actor_id);
        byActor.set(e.actor_id, { count: (found?.count ?? 0) + 1, last: found?.last ?? e.timestamp });
      });
      return {
        items: rows.slice((page - 1) * perPage, page * perPage),
        total: rows.length,
        page,
        per_page: perPage,
        event_types: eventTypes,
        operations: Object.fromEntries(eventTypes.map((t) => [t, LABEL[t] ?? t])),
        denied_total: inWindow.filter((e) => e.decision === 'denied').length,
        by_actor: [...byActor.entries()].sort((a, b) => b[1].count - a[1].count).slice(0, 10)
          .map(([actor_id, details]) => ({ actor_id, ...details })),
        other_actor_events: Math.max(0, rows.length - [...byActor.values()]
          .sort((a, b) => b.count - a.count).slice(0, 10).reduce((sum, value) => sum + value.count, 0)),
        origin_counts: null,
        hidden_user_operations: 0,
        retention_days: days,
      };
    },
  };
  return { fixture, queries };
}

export default function auditFixture(): BffFixture {
  return createAuditMock().fixture;
}
