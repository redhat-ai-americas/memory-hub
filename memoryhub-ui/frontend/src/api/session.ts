import type { AuthStatus, Me, NavCounts, PublicConfig } from '@/types';
import { get, post } from './http';

/** Session (oauth-proxy principal). */
export const sessionApi = {
  me: () => get<Me>('/me'),
  authStatus: () => get<AuthStatus>('/auth/status'),
  logout: () => post<{ ok: boolean; redirect?: string; method?: 'GET' | 'POST' }>('/auth/logout'),
  navCounts: () => get<NavCounts>('/nav-counts'),
  publicConfig: () => get<PublicConfig>('/public-config'),
};
