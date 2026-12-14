/**
 * Memory browser mock (#712), shaped like Core memory views behind
 * memoryhub-ui/backend (#772): browse rows with `lifecycle`,
 * `pending_requests` and the full `capabilities` set, the timeline over the
 * same selection, the paged version chain, quarantine and release through
 * the bulk route, and a moderator's hard-delete request.
 *
 * The default export answers only the routes the base mock lacks. A spec
 * that needs state (rows that change, calls with their query) creates
 * `memoryBrowser(role)` and passes it to mockBff.
 */
import { reply, type BffFixture, type Role } from './fixtures';

export const ROUTES: [string, RegExp][] = [
  ['GET', /^\/api\/browse\/saved-queries$/],
  ['POST', /^\/api\/browse\/saved-queries$/],
  ['PATCH', /^\/api\/browse\/saved-queries\/[^/]+$/],
  ['DELETE', /^\/api\/browse\/saved-queries\/[^/]+$/],
  ['GET', /^\/api\/memories\/timeline$/],
  ['GET', /^\/api\/memories\/timeline\/points$/],
  ['GET', /^\/api\/memory\/[^/]+\/versions$/],
  ['POST', /^\/api\/memory\/[^/]+\/hard-delete-request$/],
];

export const LIVE = '11111111-1111-4111-8111-111111111111';
export const HELD = '66666666-6666-4666-8666-666666666666';
export const GONE = '77777777-7777-4777-8777-777777777777';
export const READONLY = '88888888-8888-4888-8888-888888888888';

type Lifecycle = 'active' | 'quarantined' | 'deleted';
type Pending = { kind: 'restore' | 'hard_delete'; mine: boolean };
export type Row = ReturnType<typeof makeRow>;

const DAY = 86_400_000;
const NOW = Date.UTC(2026, 10, 18, 12);
const daysAgo = (n: number) => new Date(NOW - n * DAY).toISOString();

const makeRow = (id: string, stub: string, scope: string, lifecycle: Lifecycle, createdDaysAgo: number, moderated: boolean, role: Role) => {
  const admin = role === 'admin';
  const row = {
    id,
    stub,
    content_preview: `${stub}. Full text.`,
    scope,
    scope_id: scope === 'project' ? 'atlas-planner' : null,
    owner_id: admin ? null : 'mchen',
    actor_id: admin ? null : 'claude-code-mchen',
    driver_id: admin ? null : 'mchen',
    domains: ['robotics'],
    weight: 0.7,
    version: 1,
    is_current: true,
    status: lifecycle === 'quarantined' ? 'quarantined' : 'active',
    lifecycle,
    pending_requests: [] as Pending[],
    content_type: 'text',
    branch_count: 0,
    branch_summary: [],
    open_contradictions: 0,
    near_duplicate: null,
    created_at: daysAgo(createdDaysAgo),
    updated_at: daysAgo(createdDaysAgo),
    deleted_at: lifecycle === 'deleted' ? daysAgo(1) : null,
    relevant_until: null,
    score: null,
    entities: [],
    entity_count: 0,
    redacted: lifecycle === 'deleted' && admin,
    capabilities: {} as Record<string, boolean | string[]>,
    can_delete: false,
  };
  return { ...row, moderated };
};

/** Capabilities as Core computes them for this row and role. */
const withCapabilities = (role: Role, r: Row): Row => {
  const admin = role === 'admin';
  const moderate = admin && r.moderated && r.lifecycle !== 'deleted';
  const write = r.lifecycle === 'active' && (admin ? r.id === LIVE : r.id !== READONLY);
  const pending = new Set(r.pending_requests.map((p) => p.kind));
  const capabilities = {
    write,
    moderate,
    delete: write,
    quarantine: moderate && r.lifecycle === 'active',
    unquarantine: moderate && r.lifecycle === 'quarantined',
    report_contradiction: write,
    request_restore: false,
    request_hard_delete: admin && r.moderated && !pending.has('hard_delete'),
    promote: write ? ['organizational'] : [],
  };
  return { ...r, status: r.lifecycle === 'quarantined' ? 'quarantined' : 'active', capabilities, can_delete: write };
};

export interface MemoryBrowserFixture extends BffFixture {
  /** "METHOD /path?query" for every call this fixture answered. */
  calls: string[];
  rows: Row[];
  saved: { id: string; name: string; filters: Record<string, unknown>; created_at: string; updated_at: string }[];
  /** Answer the next hard-delete request with 409, as a server with an open request does. */
  conflictNext: boolean;
}

const strip = ({ moderated: _m, ...row }: Row) => row;

export function memoryBrowser(role: Role): MemoryBrowserFixture {
  const fixture: MemoryBrowserFixture = {
    calls: [],
    conflictNext: false,
    saved: [],
    rows: [
      makeRow(LIVE, 'Gripper torque limit is 11.5 N·m', 'project', 'active', 0, true, role),
      makeRow(READONLY, 'Organization travel policy', 'organizational', 'active', 9, false, role),
      makeRow(HELD, 'Customer contract number for Atlas', 'project', 'quarantined', 3, true, role),
      makeRow(GONE, 'Leaked staging credential', 'project', 'deleted', 3, true, role),
    ],
    routes: [
      ...ROUTES,
      ['GET', /^\/api\/memories\/browse$/],
      ['POST', /^\/api\/memories\/bulk$/],
    ],
    respond: (r, method, path, url, body) => {
      fixture.calls.push(`${method} ${path}${url.search}`);
      if (path === '/api/browse/saved-queries') {
        if (method === 'GET') return { items: fixture.saved };
        const submitted = body as { name: string; filters: Record<string, unknown> };
        if (!submitted.name?.trim()) return reply(422, { detail: 'Name required' });
        const item = {
          id: '99999999-9999-4999-8999-' + String(fixture.saved.length + 1).padStart(12, '0'),
          name: submitted.name, filters: submitted.filters, created_at: daysAgo(0), updated_at: daysAgo(0),
        };
        fixture.saved.push(item);
        return reply(201, item);
      }
      const savedId = path.match(/^\/api\/browse\/saved-queries\/([^/]+)$/)?.[1];
      if (savedId) {
        const index = fixture.saved.findIndex((item) => item.id === savedId);
        if (index < 0) return reply(404, { detail: 'Saved query not found' });
        if (method === 'DELETE') { fixture.saved.splice(index, 1); return reply(204); }
        fixture.saved[index].name = (body as { name: string }).name;
        return fixture.saved[index];
      }
      const user = r === 'user';
      const tab = url.searchParams.get('tab') || 'current';
      const scopes = url.searchParams.getAll('scope');
      const from = url.searchParams.get('created_from');
      const to = url.searchParams.get('created_to');
      const rows = fixture.rows.map((row) => withCapabilities(r, row));
      const inTab = (row: Row) =>
        tab === 'current' ? row.lifecycle === 'active' : tab === 'all' ? row.lifecycle !== 'deleted' : row.lifecycle === tab;
      const selected = rows.filter(
        (row) =>
          (!user || row.lifecycle === 'active') &&
          inTab(row) &&
          (!scopes.length || scopes.includes(row.scope)) &&
          (!from || row.created_at.slice(0, 10) >= from) &&
          (!to || row.created_at.slice(0, 10) <= to),
      );
      if (path === '/api/memories/browse') {
        if (user && (tab === 'quarantined' || tab === 'deleted')) return reply(403, { detail: 'Memory state forbidden' });
        const visible = rows.filter((row) => !user || row.lifecycle === 'active');
        return {
          items: selected.map(strip),
          total: selected.length,
          page: 1,
          per_page: 20,
          search_mode: 'none',
          metadata_only: !user,
          hidden_scopes: user ? [] : ['user', 'enterprise'],
          tab_counts: {
            current: visible.filter((x) => x.lifecycle === 'active').length,
            all: visible.filter((x) => x.lifecycle !== 'deleted').length,
            quarantined: user ? 0 : visible.filter((x) => x.lifecycle === 'quarantined').length,
            deleted: user ? 0 : visible.filter((x) => x.lifecycle === 'deleted').length,
          },
          facets: {
            scopes: [...new Set(visible.map((x) => x.scope))].map((value) => ({ value, count: visible.filter((x) => x.scope === value).length })),
            writers: user ? [{ value: 'claude-code-mchen', count: visible.length }] : [],
            projects: [{ value: 'atlas-planner', count: 3 }],
            domains: [{ value: 'robotics', count: visible.length }],
            flags: { contradicted: 0, has_branches: 0, near_duplicate: null },
          },
        };
      }
      if (path === '/api/memories/timeline') {
        const bucket = url.searchParams.get('bucket') || 'day';
        const field = url.searchParams.get('field') || 'created';
        const counts = new Map<string, number>();
        selected.forEach((row) => {
          const d = new Date(field === 'created' ? row.created_at : row.updated_at);
          let start = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
          if (bucket === 'week') start -= ((new Date(start).getUTCDay() + 6) % 7) * DAY;
          if (bucket === 'month') start = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1);
          const key = new Date(start).toISOString().slice(0, 10);
          counts.set(key, (counts.get(key) ?? 0) + 1);
        });
        const buckets = [...counts.entries()].sort().map(([start, count]) => ({ start, count }));
        return { bucket, field, buckets, total: selected.length, truncated: false };
      }
      if (path === '/api/memories/timeline/points') {
        const field = url.searchParams.get('field') === 'updated' ? 'updated_at' : 'created_at';
        const days = Number(url.searchParams.get('days') || 0);
        const now = new Date(NOW).toISOString();
        const points = selected
          .filter((row) => !days || Date.parse(row[field]) >= NOW - days * DAY)
          .sort((a, b) => Date.parse(b[field]) - Date.parse(a[field]));
        const max = Number(url.searchParams.get('max_items') || 1500);
        return {
          items: points.slice(0, max).map((row) => ({
            id: row.id, at: row[field], scope: row.scope, scope_id: row.scope_id,
            stub: row.redacted ? 'Content hidden' : row.stub, weight: row.weight,
            created_at: row.created_at, updated_at: row.updated_at, version: row.version,
            owner_id: user ? row.owner_id : null,
            domains: row.redacted ? [] : row.domains, redacted: row.redacted,
          })),
          total: points.length,
          first: points.length ? points[points.length - 1][field] : null,
          now,
          truncated: points.length > max,
        };
      }
      if (path === '/api/memories/bulk') {
        const { action, ids, weight } = body as { action: string; ids: string[]; weight?: number };
        if (action === 'weight') {
          const done: { id: string; version_id: string }[] = [];
          const errors: { id: string; code: string }[] = [];
          for (const id of ids) {
            const row = fixture.rows.find((candidate) => candidate.id === id);
            if (!row || !withCapabilities(r, row).capabilities.write) {
              errors.push({ id, code: 'not_found' });
            } else {
              row.weight = weight!;
              row.version += 1;
              done.push({ id, version_id: `new-${id}` });
            }
          }
          return { done, errors };
        }
        const want = action === 'quarantine' ? 'active' : 'quarantined';
        const targets = fixture.rows.filter((row) => ids.includes(row.id));
        if (targets.some((row) => !withCapabilities(r, row).capabilities[action === 'quarantine' ? 'quarantine' : 'unquarantine'])) {
          return reply(404, { detail: 'Memory not found' });
        }
        targets.forEach((row) => {
          if (row.lifecycle === want) row.lifecycle = action === 'quarantine' ? 'quarantined' : 'active';
        });
        return { done: ids, errors: [] };
      }
      const hardDelete = path.match(/^\/api\/memory\/([^/]+)\/hard-delete-request$/);
      if (hardDelete) {
        const row = fixture.rows.find((x) => x.id === hardDelete[1]);
        if (!row || user) return reply(404, { detail: 'Memory not found' });
        if (fixture.conflictNext || row.pending_requests.some((p) => p.kind === 'hard_delete')) {
          fixture.conflictNext = false;
          return reply(409, { detail: { message: 'This memory already has an open hard-delete request', request_id: null } });
        }
        if (!(body as { reason?: string }).reason?.trim()) return reply(422, { detail: 'reason is required' });
        row.pending_requests = [...row.pending_requests, { kind: 'hard_delete', mine: true }];
        return { id: '99999999-9999-4999-8999-999999999999', kind: 'hard_delete', state: 'open' };
      }
      return defaults(r, method, path, url, body);
    },
  };
  return fixture;
}

function defaults(role: Role, method: string, path: string, url: URL, _body: unknown): unknown {
  if (path === '/api/browse/saved-queries' && method === 'GET') return { items: [] };
  if (path === '/api/memories/timeline') {
    return { bucket: url.searchParams.get('bucket') || 'day', field: url.searchParams.get('field') || 'created', buckets: [{ start: '2026-11-18', count: 2 }], total: 2, truncated: false };
  }
  if (path === '/api/memories/timeline/points') {
    return { items: [], total: 0, first: null, now: new Date(NOW).toISOString(), truncated: false };
  }
  if (/\/versions$/.test(path)) {
    const admin = role === 'admin';
    const versions = [2, 1].map((version) => ({
      id: version === 2 ? LIVE : '12121212-1212-4121-8121-121212121212',
      version,
      is_current: version === 2,
      stub: `Gripper torque limit v${version}`,
      content: `Gripper torque limit v${version}. Full text.`,
      weight: 0.8,
      owner_id: admin ? null : 'mchen',
      actor_id: admin ? null : 'claude-code-mchen',
      driver_id: admin ? null : 'mchen',
      status: 'active',
      created_at: daysAgo(version === 2 ? 0 : 5),
      deleted_at: null,
      redacted: false,
    }));
    return { versions, total_versions: 2, has_more: false, offset: 0 };
  }
  if (method === 'POST' && /hard-delete-request$/.test(path)) {
    return role === 'admin' ? { id: '99999999-9999-4999-8999-999999999999', kind: 'hard_delete', state: 'open' } : reply(404, { detail: 'Memory not found' });
  }
  return reply(404, { detail: 'Not Found' });
}

/** Only the routes the base mock lacks, so other pages keep the base browse rows. */
export default (role: Role): BffFixture => ({
  routes: ROUTES,
  respond: (r, method, path, url, body) => defaults(r ?? role, method, path, url, body),
});

/* ------------------------------------------------------------------ */
/* Memory page (#713)                                                  */
/* ------------------------------------------------------------------ */

export const PAGE_ID = '13131313-1313-4131-8131-131313131313';
export const ENTITY = '33333333-3333-4333-8333-333333333333';

type PageKind = 'live' | 'removed' | 'quarantined';

export interface MemoryPageFixture extends BffFixture {
  calls: string[];
  /** Request bodies by "METHOD /path". */
  bodies: Record<string, unknown>;
  pending: Pending[];
  lifecycle: Lifecycle;
}

const versionEntry = (n: number, role: Role) => ({
  id: n === 120 ? PAGE_ID : `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`,
  version: n,
  is_current: n === 120,
  stub: `Torque limit revision ${n}`,
  content: `Torque limit revision ${n}.`,
  weight: n === 120 ? 0.9 : 0.6,
  owner_id: role === 'admin' ? null : 'mchen',
  actor_id: role === 'admin' ? null : n % 2 ? 'claude-code-mchen' : 'mchen',
  driver_id: role === 'admin' ? null : 'mchen',
  status: 'active',
  created_at: new Date(NOW - (120 - n) * 3_600_000).toISOString(),
  deleted_at: null,
  redacted: false,
});

/**
 * One memory as GET /api/memory/{id}/context returns it (#772): 120 versions,
 * the newest 100 in the context and the rest from /versions; lifecycle,
 * pending requests and capabilities change with the requests the page sends.
 */
export function memoryPage(role: Role, kind: PageKind): MemoryPageFixture {
  const admin = role === 'admin';
  const fixture: MemoryPageFixture = {
    calls: [],
    bodies: {},
    pending: [],
    lifecycle: kind === 'live' ? 'active' : kind === 'removed' ? 'deleted' : 'quarantined',
    routes: [
      ['GET', /^\/api\/memory\/[^/]+\/context$/],
      ['GET', /^\/api\/memory\/[^/]+\/versions$/],
      ['GET', /^\/api\/memory\/[^/]+\/access-log$/],
      ['GET', /^\/api\/memory\/[^/]+\/usage$/],
      ['GET', /^\/api\/memory\/[^/]+\/source$/],
      ['POST', /^\/api\/memories\/bulk$/],
      ['POST', /^\/api\/memory\/[^/]+\/hard-delete-request$/],
      ['POST', /^\/api\/me\/requests$/],
    ],
    respond: (_r, method, path, url, body) => {
      const key = `${method} ${path}`;
      fixture.calls.push(`${key}${url.search}`);
      if (body !== undefined) fixture.bodies[key] = body;
      const removed = fixture.lifecycle !== 'active';
      // The author of a removed memory sees it without its content; so does an Admin once it is deleted.
      const redacted = (!admin && removed) || fixture.lifecycle === 'deleted';
      if (path.endsWith('/access-log')) {
        if (admin) return reply(403, { detail: 'Per-person activity is not shown to admins' });
        return { total: 1, page: 1, per_page: 50, days: Number(url.searchParams.get('days') ?? 30), items: [{ id: 7, timestamp: daysAgo(1), event_type: 'memory.read',
          operation: 'Memory read', actor_id: 'mchen', driver_id: 'claude-code-mchen', decision: 'allowed' }] };
      }
      if (path.endsWith('/usage')) return { days: Number(url.searchParams.get('days') ?? 30), served: 8, used: 3,
        skipped: 2, full: 3, use_rate: 0.6, reads: 1, last: daysAgo(1), full_text: true };
      if (path.endsWith('/source')) return { source: 'agent', upstream_trust_level: 'trusted',
        actor_id: admin || redacted ? null : 'mchen', created_at: daysAgo(5),
        document_id: redacted ? null : 'doc-17', conversation_id: redacted ? null : 'thread-9', extraction_run_id: null,
        provenance: redacted ? [] : [{ id: '91919191-9191-4919-8919-919191919191', content: 'From the Atlas runbook', created_at: daysAgo(4) }] };
      if (path.endsWith('/context')) {
        const kinds = new Set(fixture.pending.map((p) => p.kind));
        const write = !admin && !removed;
        const versions = Array.from({ length: 100 }, (_, i) => versionEntry(120 - i, role)).map((v) =>
          redacted ? { ...v, stub: 'Content hidden', content: '', redacted: true } : v,
        );
        return {
          memory: {
            id: PAGE_ID,
            stub: redacted ? 'Content hidden' : 'Torque limit revision 120',
            scope: 'project',
            scope_id: 'atlas-planner',
            owner_id: admin ? null : 'mchen',
            weight: 0.9,
            version: 120,
            is_current: fixture.lifecycle !== 'deleted',
            status: fixture.lifecycle === 'quarantined' ? 'quarantined' : 'active',
            lifecycle: fixture.lifecycle,
            created_at: daysAgo(5),
            updated_at: daysAgo(0),
            redacted,
            capabilities: {
              write,
              moderate: admin && !removed,
              delete: write,
              quarantine: admin && fixture.lifecycle === 'active',
              unquarantine: admin && fixture.lifecycle === 'quarantined',
              report_contradiction: write,
              request_restore: !admin && removed && !kinds.has('restore'),
              request_hard_delete: admin && !kinds.has('hard_delete'),
              promote: write ? ['project', 'organizational'] : [],
            },
            pending_requests: fixture.pending,
            can_delete: write,
            content: redacted ? '' : 'Torque limit revision 120.',
            logical_id: PAGE_ID,
            parent_id: null,
            branch_type: null,
            actor_id: admin ? null : 'claude-code-mchen',
            driver_id: admin ? null : 'mchen',
            tenant_id: 'lumen-eng',
            domains: redacted ? [] : ['robotics'],
            content_type: 'text',
            source: 'agent',
            metadata: null,
            upstream_trust_level: 'trusted',
            relevant_until: null,
            deleted_at: fixture.lifecycle === 'deleted' ? daysAgo(1) : null,
            expires_at: null,
            embedding_dims: redacted ? null : 384,
            injection: 'full',
            full_content_threshold: 0.8,
            entities: redacted ? [] : [{ id: ENTITY, name: 'Atlas arm', type: 'object' }],
          },
          versions,
          total_versions: 120,
          branches: [],
          relationships: [],
          relationships_omitted: 0,
          contradictions: [],
          contradiction_threshold: 5,
          similar: [],
          access_count: 3,
        };
      }
      if (path.endsWith('/versions')) {
        const offset = Number(url.searchParams.get('offset') || 0);
        const limit = Number(url.searchParams.get('limit') || 20);
        const all = Array.from({ length: 120 }, (_, i) => versionEntry(120 - i, role));
        return { versions: all.slice(offset, offset + limit), total_versions: 120, has_more: offset + limit < 120, offset };
      }
      if (path === '/api/memories/bulk') {
        const { action } = body as { action: string };
        fixture.lifecycle = action === 'quarantine' ? 'quarantined' : 'active';
        return { done: [PAGE_ID], errors: [] };
      }
      if (path.endsWith('/hard-delete-request')) {
        if (fixture.pending.some((p) => p.kind === 'hard_delete')) return reply(409, { detail: { message: 'open', request_id: null } });
        fixture.pending = [...fixture.pending, { kind: 'hard_delete', mine: true }];
        return { id: '99999999-9999-4999-8999-999999999999', kind: 'hard_delete', state: 'open' };
      }
      if (path === '/api/me/requests') {
        const { kind } = body as { kind: string };
        if (kind === 'restore') {
          if (fixture.pending.some((p) => p.kind === 'restore')) return reply(409, { detail: 'already open' });
          fixture.pending = [...fixture.pending, { kind: 'restore', mine: true }];
        }
        return { id: '98989898-9898-4989-8989-989898989898', state: 'open' };
      }
      return reply(404, { detail: 'Not Found' });
    },
  };
  return fixture;
}
