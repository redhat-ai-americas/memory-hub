import { reply, type BffFixture, type Role } from './fixtures';
import type { TrustedIssuer } from '../src/types/oauthPolicy';

export function createOauthPolicyMock(role: Role) {
  const items: TrustedIssuer[] = [];
  const keys: Record<string, Record<string, unknown>[]> = {
    'claude-code-mchen': [{ id: 'key-personal', client_id: 'claude-code-mchen', prefix: 'mh-key-a', label: 'Maya laptop', created_by: 'mchen', created_at: '2026-11-18T12:00:00Z', expires_at: null, last_used_at: '2026-11-18T12:00:00Z', revoked_at: null, revoked_by: null }],
    'curator-agent': [{ id: 'key-service', client_id: 'curator-agent', prefix: 'mh-key-b', label: 'CI runner', created_by: 'dosei', created_at: '2026-11-18T12:00:00Z', expires_at: null, last_used_at: '2026-11-18T12:00:00Z', revoked_at: null, revoked_by: null }],
  };
  const calls: string[] = [];
  const fixture: BffFixture = {
    routes: [
      ['GET', /^\/api\/clients\/policy$/], ['GET', /^\/api\/clients\/issuers$/],
      ['POST', /^\/api\/clients\/issuers$/],
      ['POST', /^\/api\/clients\/issuers\/[^/]+\/verify$/], ['POST', /^\/api\/clients\/issuers\/[^/]+\/disable$/],
      ['GET', /^\/api\/clients\/service-keys$/],
      ['GET', /^\/api\/clients\/[^/]+\/keys$/], ['POST', /^\/api\/clients\/[^/]+\/keys$/],
      ['POST', /^\/api\/clients\/[^/]+\/keys\/[^/]+\/revoke$/],
    ],
    respond: (_role, method, path, url, body) => {
      if (path === '/api/clients/policy') return { connection_methods: 'oauth_keys', key_lifetime_days: 90, key_lifetime_max_days: 365, can_create: true, identity_types: ['service'], scopes: ['memory:read:organizational'], default_scopes: ['memory:read:organizational'] };
      if (path === '/api/clients/service-keys') {
        if (role !== 'admin') return reply(403, { detail: 'Only an Admin lists service keys' });
        const all = (keys['curator-agent'] ?? []).map((key) => ({ ...key,
          client_name: 'curator-agent', client_active: true,
          created_by: key.created_by === 'dosei' ? 'dosei' : null, revoked_by: null,
        }));
        const offset = Number(url.searchParams.get('offset') ?? 0);
        const limit = Number(url.searchParams.get('limit') ?? 50);
        return { items: all.slice(offset, offset + limit), total: all.length, offset, limit };
      }
      if (/^\/api\/clients\/[^/]+\/keys(?:\/[^/]+\/revoke)?$/.test(path)) {
        const clientId = path.split('/')[3];
        const list = keys[clientId] ?? (keys[clientId] = []);
        if (method === 'GET') return { items: list };
        if (path.endsWith('/revoke')) {
          const row = list.find((item) => item.id === path.split('/')[5]);
          if (!row) return reply(404, { detail: 'Key not found' });
          row.revoked_at = new Date().toISOString(); row.revoked_by = role === 'admin' ? 'dosei' : 'mchen';
          return row;
        }
        const input = body as { label: string; expires_in_days?: number };
        const row = { id: `key-${list.length + 1}`, client_id: clientId, prefix: 'mh-key-new', label: input.label,
          created_by: role === 'admin' ? 'dosei' : 'mchen', created_at: new Date().toISOString(), expires_at: null,
          last_used_at: null, revoked_at: null, revoked_by: null };
        list.push(row);
        return { ...row, api_key: 'mh-key-new-secret' };
      }
      if (role !== 'admin') return reply(403, { detail: 'Only platform admins manage trusted issuers' });
      if (method === 'GET') return { items };
      calls.push(`${method} ${path}`);
      if (path === '/api/clients/issuers') {
        const input = body as { issuer: string; audience: string; jwks: { keys?: { kid?: string }[] } };
        const row = { id: `issuer-${items.length + 1}`, issuer: input.issuer, audience: input.audience, key_ids: (input.jwks.keys ?? []).map((key) => key.kid ?? ''), active: false, verified_at: null };
        items.push(row);
        return row;
      }
      const row = items.find((item) => item.id === path.split('/')[4]);
      if (!row) return reply(404, { detail: 'Issuer not found' });
      if (path.endsWith('/verify')) {
        if ((body as { proof_token: string }).proof_token !== 'signed-proof') return reply(422, { detail: 'Issuer proof token is invalid' });
        row.active = true;
        row.verified_at = new Date().toISOString();
      } else row.active = false;
      return row;
    },
  };
  return { fixture, calls, items };
}

export default (role: Role) => createOauthPolicyMock(role).fixture;
