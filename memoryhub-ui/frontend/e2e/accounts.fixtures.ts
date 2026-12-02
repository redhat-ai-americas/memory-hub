import { reply, type BffFixture, type Role } from './fixtures';
import type { AccountRow, AccountsResponse } from '../src/types/accounts';

export function createAccountsMock(role: Role) {
  const rows: AccountRow[] = [
    { id: 'p-admin', username: 'dosei', role: 'admin', status: 'active', role_source: 'direct', last_sign_in: null },
    { id: 'p-user', username: 'mchen', role: 'user', status: 'active', role_source: 'direct', last_sign_in: null },
    { id: null, username: 'jlee', role: 'user', status: 'not_signed_in', role_source: 'external', last_sign_in: null },
  ];
  const calls: { method: string; path: string; body: unknown }[] = [];
  const response = (): AccountsResponse => ({ items: rows, group_grants: [{ group: 'engineers', role: 'user' }], note: 'Individual activity is hidden.' });
  const fixture: BffFixture = {
    routes: [
      ['GET', /^\/api\/accounts$/], ['GET', /^\/api\/accounts\/policy$/],
      ['PATCH', /^\/api\/accounts\/[^/]+$/], ['PUT', /^\/api\/accounts\/grants\/[^/]+$/], ['DELETE', /^\/api\/accounts\/grants\/[^/]+$/],
    ],
    respond: (_role, method, path, _url, body) => {
      if (role !== 'admin') return reply(403, { detail: 'Admin role required' });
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
  return { fixture, calls, rows };
}

export default (role: Role) => createAccountsMock(role).fixture;
