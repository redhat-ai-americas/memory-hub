import { post } from './http';

export interface NewContextPack {
  name: string;
  description?: string;
  pinned?: string[];
  queries?: { query: string; max_results: number; weight_threshold: number; project?: string | null }[];
  token_budget?: number;
}

/** One creation contract shared by Search playground and Knowledge. */
export const contextPacksApi = {
  create: (body: NewContextPack) => post<{ id: string }>('/context-packs', body),
};
