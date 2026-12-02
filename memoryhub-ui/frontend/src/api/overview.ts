import type { OverviewSnapshot, SearchComponentHealth, StatsResponse } from '@/types';
import { get, qs } from './http';

/** Overview. */
export const overviewApi = {
  stats: () => get<StatsResponse>('/stats'),
  snapshot: (days: 1 | 7 | 30) => get<OverviewSnapshot>(`/overview${qs({ days })}`),
  searchHealth: () => get<SearchComponentHealth>('/search/health'),
};
