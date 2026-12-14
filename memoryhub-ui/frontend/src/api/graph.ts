import type { BrowseParams, GraphAll, GraphNeighbourhood, GraphPrefer } from '@/types';
import { get, qs } from './http';

/** Memory graph. */
export const graphApi = {
  graphAll: (
    params: BrowseParams & {
      types?: string[];
      max_nodes?: number;
      min_weight?: number;
      project?: string;
      entity?: string;
      prefer?: GraphPrefer;
    } = {},
  ) => get<GraphAll>(`/graph/all${qs(params as Record<string, unknown>)}`),
  neighbourhood: (params: BrowseParams & { focus?: string; depth?: number; types?: string[]; max_nodes?: number }) =>
    get<GraphNeighbourhood>(`/graph/neighbourhood${qs(params as Record<string, unknown>)}`),
};
