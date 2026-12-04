import type { HealthItem, OverviewRange, OverviewSnapshot, StatsResponse } from '@/types';
import { get, qs } from './http';

/** Overview. */
export const overviewApi = {
  stats: () => get<StatsResponse>('/stats'),
  snapshot: (days: 1 | 7 | 30) => get<OverviewSnapshot>(`/overview${qs({ days })}`),
  tenantSnapshot: (period: OverviewRange) => get<OverviewSnapshot>(`/overview${qs({ period })}`),
  componentHealth: () => get<{ items: HealthItem[] }>('/operations/component-health'),
  myRequestCounts: () => get<{ counts: { open: number } }>('/me/requests'),
  reviewCounts: () => get<{ counts: Record<string, number> }>('/review?per_page=1'),
  quotaUsage: () => get<{ used: number; limit: number | null; remaining: number | null }>('/admin/quota-usage'),
  contextAssembly: () => get<{ runs: number; avg: { tokens: number } }>('/search/health?days=7'),
};
