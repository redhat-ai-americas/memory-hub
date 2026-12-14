import type { StatsResponse } from '@/types';
import { get } from './http';

/** Overview. */
export const overviewApi = {
  stats: () => get<StatsResponse>('/stats'),
};
