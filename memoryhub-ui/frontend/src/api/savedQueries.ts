import type { SavedQuery } from '@/types/search';
import { del, get, patch, post } from './http';

export interface SavedQueryDraft {
  name: string;
  request: { query: string; max_results: number };
  expected?: string[];
  visibility?: 'private' | 'project';
  project?: string | null;
}

/** Named playground queries and retrieval checks share one Core-backed store. */
export const savedQueriesApi = {
  list: () => get<{ items: SavedQuery[]; checks: number }>('/saved-queries'),
  create: (body: SavedQueryDraft) => post<{ id: string }>('/saved-queries', body),
  update: (id: string, body: Partial<SavedQueryDraft>) => patch<{ ok: boolean }>(`/saved-queries/${encodeURIComponent(id)}`, body),
  remove: (id: string) => del<void>(`/saved-queries/${encodeURIComponent(id)}`),
};
