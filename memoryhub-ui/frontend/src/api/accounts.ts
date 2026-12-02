import { del, enc, get, patch, put } from './http';
import type { AccountPolicy, AccountsResponse } from '@/types/accounts';

export const accountsApi = {
  accounts: () => get<AccountsResponse>('/accounts'),
  policy: () => get<AccountPolicy>('/accounts/policy'),
  status: (id: string, status: 'active' | 'disabled') => patch<void>(`/accounts/${enc(id)}`, { status }),
  grant: (username: string, role: 'admin' | 'user') => put<void>(`/accounts/grants/${enc(username)}`, { role }),
  revokeGrant: (username: string) => del<void>(`/accounts/grants/${enc(username)}`),
};
