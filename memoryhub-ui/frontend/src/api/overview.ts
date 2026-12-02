import type { HealthItem, OverviewSnapshot, StatsResponse } from '@/types';
import { get, qs } from './http';

/** Overview. */
export const overviewApi = {
  stats: () => get<StatsResponse>('/stats'),
  snapshot: (days: 1 | 7 | 30) => get<OverviewSnapshot>(`/overview${qs({ days })}`),
  componentHealth: () => get<{ items: HealthItem[] }>('/operations/component-health'),
};
