import { reply, type BffFixture, type Role } from './fixtures';
import type { AccountRow, AccountsResponse, DashboardInvite } from '../src/types/accounts';

export function createAccountsMock(role: Role) {
  const rows: AccountRow[] = [
    { id: 'p-admin', username: 'dosei', role: 'admin', status: 'active', role_source: 'direct', last_sign_in: null },
    { id: 'p-user', username: 'mchen', role: 'user', status: 'active', role_source: 'direct', last_sign_in: null },
    { id: null, username: 'jlee', role: 'user', status: 'not_signed_in', role_source: 'external', last_sign_in: null },
  ];
  const calls: { method: string; path: string; body: unknown }[] = [];
  const invites: DashboardInvite[] = [];
  const code = 'single-use-code-for-alice-in-the-mock';
  let accepted = false;
  const response = (): AccountsResponse => ({ items: rows, group_grants: [{ group: 'engineers', role: 'user' }], note: 'Individual activity is hidden.' });
  const fixture: BffFixture = {
    routes: [
      ['GET', /^\/api\/accounts$/], ['GET', /^\/api\/accounts\/policy$/],
      ['GET', /^\/api\/accounts\/invites$/], ['POST', /^\/api\/accounts\/invites$/],
      ['DELETE', /^\/api\/accounts\/invites\/[^/]+$/], ['POST', /^\/api\/invitations\/accept$/],
      ['PATCH', /^\/api\/accounts\/[^/]+$/], ['PUT', /^\/api\/accounts\/grants\/[^/]+$/], ['DELETE', /^\/api\/accounts\/grants\/[^/]+$/],
    ],
    respond: (_role, method, path, _url, body) => {
      if (path === '/api/invitations/accept') {
        calls.push({ method, path, body });
        if ((body as { code: string }).code !== code || accepted) return reply(404, { detail: 'Invitation unavailable' });
        accepted = true;
        invites[0].state = 'accepted';
        return { accepted: true, role: 'user' };
      }
      if (role !== 'admin') return reply(403, { detail: 'Admin role required' });
      if (path === '/api/accounts/invites') {
        if (method === 'GET') return { items: invites };
        calls.push({ method, path, body });
        const invite: DashboardInvite = {
          id: 'invite-alice', username: (body as { username: string }).username, created_by: 'dosei',
          created_at: '2026-12-02T00:00:00Z', expires_at: '2026-12-09T00:00:00Z',
          state: 'open', accepted_at: null,
        };
        invites.push(invite);
        return reply(201, { ...invite, code });
      }
      if (path.startsWith('/api/accounts/invites/')) {
        calls.push({ method, path, body });
        const invite = invites.find((item) => item.id === path.split('/').at(-1));
        if (!invite || invite.state !== 'open') return reply(404, { detail: 'Invitation unavailable' });
        invite.state = 'revoked';
        return null;
      }
      if (method === 'GET') return path.endsWith('/policy') ? { signup_mode: 'rbac', admin_personal_content: 'never', group_membership_managed_by: 'openshift' } : response();
      calls.push({ method, path, body });
      if (path.startsWith('/api/accounts/grants/')) {
        const username = decodeURIComponent(path.split('/').at(-1)!);
        const row = rows.find((item) => item.username === username);
        if (!row || row.role_source === 'external') return reply(409, { detail: 'External grant cannot be changed here' });
        row.role = method === 'DELETE' ? null : (body as { role: 'admin' | 'user' }).role;
      } else {
        const row = rows.find((item) => item.id === path.split('/').at(-1));
        if (!row || row.username === 'dosei') return reply(409, { detail: 'Cannot suspend your own profile' });
        row.status = (body as { status: 'active' | 'disabled' }).status;
      }
      return null;
    },
  };
  return { fixture, calls, rows, invites, code };
}

export default (role: Role) => createAccountsMock(role).fixture;
