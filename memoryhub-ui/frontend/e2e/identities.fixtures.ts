/**
 * Stateful mock of the identity routes (memoryhub-ui/backend identities_adapter.py
 * and identity_views.py). It applies the same privacy rules as the BFF:
 * owner names never leave the mock, only `bound` and `owned`; last use,
 * status and activity of a user agent are hidden from an admin (#667).
 */
import { reply, type BffFixture, type Role } from './fixtures';

const IDENTITY_ROUTES: [string, RegExp][] = [
  ['GET', /^\/api\/accounts$/],
  ['GET', /^\/api\/accounts\/identity-directory$/],
  ['GET', /^\/api\/identities$/],
  ['POST', /^\/api\/identities\/link$/],
  ['GET', /^\/api\/identities\/[^/]+$/],
  ['GET', /^\/api\/roles$/],
  ['GET', /^\/api\/identities\/[^/]+\/roles$/],
  ['PUT', /^\/api\/identities\/[^/]+\/roles\/[^/]+$/],
  ['DELETE', /^\/api\/identities\/[^/]+\/roles\/[^/]+$/],
  ['PUT', /^\/api\/identities\/[^/]+\/owner$/],
  ['GET', /^\/api\/clients\/[^/]+\/keys$/],
  ['POST', /^\/api\/clients\/[^/]+\/keys$/],
  ['POST', /^\/api\/clients\/[^/]+\/keys\/[^/]+\/revoke$/],
];

const DAY = 86_400_000;
const STALE_AFTER_DAYS = 30;
const PEOPLE = new Set(['mchen', 'dosei', 'jlee']);
/** A key that proves an unowned agent, for the link flow. */
export const LINKABLE_KEY = 'mh_live_unowned_robot';
export const TAKEN_KEY = 'mh_live_taken_bot';

interface Client {
  client_id: string;
  client_name: string;
  identity_type: 'user' | 'service';
  default_scopes: string[];
  active: boolean;
  created_at: string;
  owner: string | null;
  last_used_at: string | null;
}

interface Key {
  id: string;
  client_id: string;
  prefix: string;
  label: string;
  created_by: string;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  revoked_by: string | null;
}

export interface IdentitiesMock {
  handle(method: string, path: string, body: unknown, url: URL): { status: number; body: unknown } | null;
  /** Keys issued, revoked and owners set, for assertions. */
  readonly log: string[];
}

export function createIdentitiesMock(role: Role, now = Date.now()): IdentitiesMock {
  const viewer = role === 'admin' ? 'dosei' : 'mchen';
  const ago = (days: number) => new Date(now - days * DAY).toISOString();
  const hoursAgo = (h: number) => new Date(Math.floor(now / 3_600_000) * 3_600_000 - h * 3_600_000).toISOString();
  const clients: Client[] = [
    { client_id: 'claude-code-mchen', client_name: 'claude-code (Maya)', identity_type: 'user', default_scopes: ['memory:read:user', 'memory:write:user'], active: true, created_at: ago(90), owner: 'mchen', last_used_at: ago(0.1) },
    { client_id: 'cursor-mchen', client_name: 'Cursor (Maya)', identity_type: 'user', default_scopes: ['memory:read:user'], active: true, created_at: ago(2), owner: 'mchen', last_used_at: null },
    { client_id: 'old-notebook-mchen', client_name: 'Old notebook', identity_type: 'user', default_scopes: ['memory:read:user'], active: true, created_at: ago(200), owner: 'mchen', last_used_at: ago(45) },
    { client_id: 'retired-bot-mchen', client_name: 'Retired bot', identity_type: 'user', default_scopes: [], active: false, created_at: ago(300), owner: 'mchen', last_used_at: ago(100) },
    { client_id: 'copilot-jlee', client_name: 'Copilot (Jin)', identity_type: 'user', default_scopes: ['memory:read:user'], active: true, created_at: ago(60), owner: 'jlee', last_used_at: ago(1) },
    { client_id: 'curator-agent', client_name: 'curator-agent', identity_type: 'service', default_scopes: ['memory:read', 'memory:write'], active: true, created_at: ago(120), owner: 'dosei', last_used_at: ago(0.05) },
    { client_id: 'ingest-svc', client_name: 'ingest-svc', identity_type: 'service', default_scopes: ['memory:write:project'], active: true, created_at: ago(150), owner: null, last_used_at: ago(40) },
    { client_id: 'unowned-robot', client_name: 'Unowned robot', identity_type: 'user', default_scopes: ['memory:read:user'], active: true, created_at: ago(20), owner: null, last_used_at: ago(3) },
  ];
  const keys: Key[] = [
    { id: 'k1', client_id: 'claude-code-mchen', prefix: 'mh_live_a1b2', label: 'laptop', created_by: 'mchen', created_at: ago(30), expires_at: ago(-60), last_used_at: ago(0.1), revoked_at: null, revoked_by: null },
    { id: 'k2', client_id: 'claude-code-mchen', prefix: 'mh_live_c3d4', label: 'old desktop', created_by: 'mchen', created_at: ago(80), expires_at: null, last_used_at: ago(50), revoked_at: ago(40), revoked_by: 'mchen' },
    { id: 'k3', client_id: 'curator-agent', prefix: 'mh_live_e5f6', label: 'cluster', created_by: 'dosei', created_at: ago(100), expires_at: null, last_used_at: ago(0.05), revoked_at: null, revoked_by: null },
    { id: 'k4', client_id: 'copilot-jlee', prefix: 'mh_live_g7h8', label: 'workstation', created_by: 'jlee', created_at: ago(50), expires_at: null, last_used_at: ago(1), revoked_at: null, revoked_by: null },
  ];
  const log: string[] = [];
  const roles = new Map<string, Set<string>>([
    ['mchen', new Set(['analyst'])],
    ['claude-code-mchen', new Set(['researcher'])],
    ['curator-agent', new Set(['curator'])],
  ]);
  let seq = 0;

  const agents = () => new Set(clients.filter((c) => c.owner === viewer).map((c) => c.client_id));
  const visible = (c: Client) => (role === 'user' ? agents().has(c.client_id) : c.identity_type === 'service');
  const status = (c: Client) => {
    if (!visible(c)) return null;
    if (!c.active) return 'revoked';
    if (!c.last_used_at) return now - Date.parse(c.created_at) < STALE_AFTER_DAYS * DAY ? 'new' : 'stale';
    return now - Date.parse(c.last_used_at) >= STALE_AFTER_DAYS * DAY ? 'stale' : 'active';
  };
  const directoryStatus = (c: Client) => {
    if (!c.active) return 'revoked';
    if (!c.last_used_at) return now - Date.parse(c.created_at) < STALE_AFTER_DAYS * DAY ? 'new' : 'stale';
    return now - Date.parse(c.last_used_at) >= STALE_AFTER_DAYS * DAY ? 'stale' : 'active';
  };
  const view = (c: Client) => ({
    client_id: c.client_id,
    name: c.client_name,
    identity_type: c.identity_type,
    scopes: c.default_scopes,
    active: visible(c) ? c.active : null,
    created_at: c.created_at,
    bound: c.owner !== null,
    owned: c.owner === viewer,
    last_used_at: visible(c) ? c.last_used_at : null,
    status: status(c),
    ...(role === 'admin' ? { roles: [...(roles.get(c.client_id) ?? [])].sort() } : {}),
  });
  const directoryView = (c: Client) => ({
    client_id: c.client_id,
    name: c.client_name,
    identity_type: c.identity_type,
    acts_for: c.owner ?? (c.identity_type === 'service' ? 'tenant' : null),
    last_call: c.last_used_at,
    status: directoryStatus(c),
    roles: [...(roles.get(c.client_id) ?? [])].sort(),
  });
  const keyView = (c: Client, k: Key) => ({ ...k, last_used_at: visible(c) ? k.last_used_at : null });
  const reachable = () => (role === 'user' ? clients.filter((c) => c.owner === viewer) : clients);
  const find = (id: string, own = false) => {
    const c = clients.find((x) => x.client_id === id);
    if (!c || ((own || role === 'user') && c.owner !== viewer)) return null;
    return c;
  };
  const ok = (body: unknown, status = 200) => ({ status, body });
  const fail = (status: number, detail: string) => ({ status, body: { detail } });
  const activity = (c: Client) => ({
    hours: 24,
    searches: c.client_id === 'curator-agent' ? 42 : 7,
    writes: c.client_id === 'curator-agent' ? 18 : 3,
    denied: c.client_id === 'curator-agent' ? 0 : 1,
    total: c.client_id === 'curator-agent' ? 60 : 11,
    hourly: [
      { hour: hoursAgo(0), count: 4 },
      { hour: hoursAgo(2), count: 3 },
      { hour: hoursAgo(10), count: 4 },
    ],
  });

  return {
    log,
    handle(method, path, body, url) {
      if (method === 'GET' && path === '/api/accounts/identity-directory') {
        if (role !== 'admin') return fail(403, 'Admin role required');
        return ok({ items: [
          { username: 'dosei', display_name: null, status: 'active', last_call: ago(0.05) },
          { username: 'mchen', display_name: null, status: 'active', last_call: ago(0.1) },
          { username: 'jlee', display_name: null, status: 'not_signed_in', last_call: null },
        ] });
      }
      if (method === 'GET' && path === '/api/accounts') {
        if (role !== 'admin') return fail(403, 'Admin role required');
        return ok({ items: [
          { username: 'dosei', role: 'admin', status: 'active' },
          { username: 'mchen', role: 'user', status: 'active' },
          { username: 'jlee', role: 'user', status: 'not_signed_in' },
        ] });
      }
      if (method === 'GET' && path === '/api/roles') {
        const counts = new Map<string, number>();
        for (const assigned of roles.values()) for (const name of assigned) counts.set(name, (counts.get(name) ?? 0) + 1);
        const items = [...counts.keys()].sort();
        const subjects = url.searchParams.getAll('subject');
        if (subjects.length && role !== 'admin') return fail(403, 'Only platform admins inspect other identities\' role grants');
        return ok({ items, roles: role === 'admin' ? items.map((name) =>
          ({ name, members: counts.get(name), memories: name === 'curator' ? 2 : 0 })) : [],
        subject_roles: Object.fromEntries(subjects.map((subject) => [subject, [...(roles.get(subject) ?? [])]])) });
      }
      if (method === 'GET' && path === '/api/identities') {
        let items = role === 'admin' ? reachable().map(directoryView) : reachable().map(view);
        const s = url.searchParams.get('status');
        const t = url.searchParams.get('type');
        if (s) items = items.filter((i) => i.status === s);
        if (t) items = items.filter((i) => i.identity_type === t);
        return ok({ items, stale_after_days: STALE_AFTER_DAYS,
          service_api_keys: role === 'admin' ? keys.filter((key) =>
            clients.find((client) => client.client_id === key.client_id)?.identity_type === 'service').length : null });
      }
      if (method === 'POST' && path === '/api/identities/link') {
        if (role !== 'user') return fail(403, 'Agents are linked by the person who runs them');
        const apiKey = (body as { api_key?: string } | undefined)?.api_key;
        if (apiKey === TAKEN_KEY) return fail(409, 'This agent already belongs to someone; ask an Admin to reassign it');
        // The auth service answers 404 for a key no active client of the tenant holds.
        if (apiKey !== LINKABLE_KEY) return fail(404, 'No active client in this tenant holds that key');
        const c = clients.find((x) => x.client_id === 'unowned-robot')!;
        c.owner = viewer;
        log.push('link unowned-robot');
        return ok({ ...view(c), owned: true });
      }
      let m = path.match(/^\/api\/identities\/([^/]+)\/owner$/);
      if (m && method === 'PUT') {
        if (role !== 'admin') return fail(403, "Only an Admin assigns an agent's owner");
        const c = find(decodeURIComponent(m[1]));
        if (!c) return fail(404, 'Client not found');
        const owner = (body as { owner: string | null }).owner;
        if (owner !== null && !PEOPLE.has(owner)) return fail(409, `${owner} is not a person in this deployment`);
        c.owner = owner;
        log.push(`owner ${c.client_id}=${owner ?? '∅'}`);
        return ok(view(c));
      }
      m = path.match(/^\/api\/identities\/([^/]+)\/roles(?:\/([^/]+))?$/);
      if (m) {
        const id = decodeURIComponent(m[1]);
        if (!find(id)) return fail(404, 'Client not found');
        const granted = roles.get(id) ?? new Set<string>();
        if (method === 'GET' && !m[2]) return ok({ items: [...granted].sort() });
        if (role !== 'admin') return fail(403, 'Only platform admins manage agent role grants');
        const name = decodeURIComponent(m[2] ?? '');
        if (!name) return fail(422, 'Role is required');
        const changed = method === 'PUT' ? !granted.has(name) : granted.has(name);
        if (method === 'PUT') granted.add(name);
        if (method === 'DELETE') granted.delete(name);
        roles.set(id, granted);
        if (changed) log.push(`${method === 'PUT' ? 'grant' : 'revoke'} ${id} ${name}`);
        return ok({ changed, items: [...granted].sort() });
      }
      m = path.match(/^\/api\/identities\/([^/]+)$/);
      if (m && method === 'GET') {
        const c = find(decodeURIComponent(m[1]));
        if (!c) return fail(404, 'Client not found');
        return ok({ ...view(c), activity_24h: visible(c) ? activity(c) : null });
      }
      m = path.match(/^\/api\/clients\/([^/]+)\/keys$/);
      if (m) {
        const id = decodeURIComponent(m[1]);
        if (method === 'GET') {
          const c = find(id);
          if (!c) return fail(404, 'Client not found');
          return ok({ items: keys.filter((k) => k.client_id === id).map((k) => keyView(c, k)) });
        }
        if (method === 'POST') {
          const c = find(id, true);
          if (!c) return fail(404, 'Client not found');
          const { label, expires_in_days } = body as { label: string; expires_in_days?: number };
          seq += 1;
          const key: Key = {
            id: `new-${seq}`, client_id: id, prefix: `mh_live_n${seq}`, label, created_by: viewer, created_at: new Date(now).toISOString(),
            expires_at: expires_in_days ? new Date(now + expires_in_days * DAY).toISOString() : null, last_used_at: null, revoked_at: null, revoked_by: null,
          };
          keys.push(key);
          log.push(`issue ${id} ${label} ${expires_in_days ?? 'never'}`);
          return ok({ ...key, api_key: `mh_live_n${seq}_secretvalue` }, 201);
        }
      }
      m = path.match(/^\/api\/clients\/([^/]+)\/keys\/([^/]+)\/revoke$/);
      if (m && method === 'POST') {
        const c = find(decodeURIComponent(m[1]));
        const k = keys.find((x) => x.id === decodeURIComponent(m![2]) && x.client_id === c?.client_id);
        if (!c || !k) return fail(404, 'Key not found');
        k.revoked_at = new Date(now).toISOString();
        k.revoked_by = viewer;
        log.push(`revoke ${c.client_id} ${k.id}`);
        return ok(keyView(c, k));
      }
      return null;
    },
  };
}

/** The identities mock as a page fixture; `log` lists owners set, keys issued and revoked. */
export default function identitiesFixture(role: Role): BffFixture & { log: readonly string[] } {
  const mock = createIdentitiesMock(role);
  return {
    routes: IDENTITY_ROUTES,
    log: mock.log,
    respond: (_role, method, path, url, body) => {
      const answer = mock.handle(method, path, body, url);
      if (!answer) return undefined;
      return answer.status >= 400 ? reply(answer.status, answer.body) : answer.body;
    },
  };
}
