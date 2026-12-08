import { del, enc, get, patch, post, put } from './http';
import type { AccountPolicy, AccountsResponse, CreatedInvite, DashboardInvite } from '@/types/accounts';

export const accountsApi = {
  accounts: () => get<AccountsResponse>('/accounts'),
  policy: () => get<AccountPolicy>('/accounts/policy'),
  status: (id: string, status: 'active' | 'disabled') => patch<void>(`/accounts/${enc(id)}`, { status }),
  grant: (username: string, role: 'admin' | 'user') => put<void>(`/accounts/grants/${enc(username)}`, { role }),
  revokeGrant: (username: string) => del<void>(`/accounts/grants/${enc(username)}`),
  invites: () => get<{ items: DashboardInvite[] }>('/accounts/invites'),
  createInvite: (username: string) => post<CreatedInvite>('/accounts/invites', { username }),
  revokeInvite: (id: string) => del<void>(`/accounts/invites/${enc(id)}`),
  acceptInvite: (code: string) => post<{ accepted: boolean; role: 'user' }>('/invitations/accept', { code }),
};
