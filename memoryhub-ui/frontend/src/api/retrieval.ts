import type { CheckRun, ChecksOverview, OperationsResponse, SavedQuery, SearchHealth } from '@/types';
import { del, get, patch, post, qs } from './http';

export interface CheckDraft {
  name: string;
  request: Record<string, unknown> & { query: string; max_results: number };
  expected: string[];
  visibility: 'private' | 'project';
  project: string | null;
}

/** Retrieval checks and operational history; all ranking remains in Core. */
export const retrievalApi = {
  saved: () => get<{ items: SavedQuery[]; checks: number }>('/saved-queries'),
  create: (body: CheckDraft) => post<{ id: string }>('/saved-queries', body),
  update: (id: string, body: CheckDraft) => patch<{ ok: boolean }>(`/saved-queries/${encodeURIComponent(id)}`, body),
  remove: (id: string) => del<void>(`/saved-queries/${encodeURIComponent(id)}`),
  checks: () => get<ChecksOverview>('/checks'),
  run: (ids?: string[]) => post<CheckRun>(`/checks/run${qs({ ids })}`),
  runDetail: (id: string) => get<CheckRun>(`/checks/runs/${encodeURIComponent(id)}`),
  health: (days: 1 | 7 | 30) => get<SearchHealth>(`/search/health${qs({ days })}`),
  probe: () => get<Record<string, unknown>>('/search/health'),
  operations: (days: 1 | 7 | 30, status?: string, kind?: string, correlation_id?: string) =>
    get<OperationsResponse>(`/operations${qs({ days, status, kind, correlation_id })}`),
  retry: (id: string) => post<{ ok: boolean }>(`/operations/${encodeURIComponent(id)}/retry`),
};
