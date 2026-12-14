import type { CheckRun, ChecksOverview, OperationsResponse, SearchHealth } from '@/types';
import { get, post, qs } from './http';
import { savedQueriesApi, type SavedQueryDraft } from './savedQueries';

export interface CheckDraft extends SavedQueryDraft {
  expected: string[];
  visibility: 'private' | 'project';
  project: string | null;
}

/** Retrieval checks and operational history; all ranking remains in Core. */
export const retrievalApi = {
  saved: savedQueriesApi.list,
  create: savedQueriesApi.create,
  update: savedQueriesApi.update,
  remove: savedQueriesApi.remove,
  checks: () => get<ChecksOverview>('/checks'),
  run: (ids?: string[]) => post<CheckRun>(`/checks/run${qs({ ids })}`),
  runDetail: (id: string) => get<CheckRun>(`/checks/runs/${encodeURIComponent(id)}`),
  health: (days: 1 | 7 | 30) => get<SearchHealth>(`/search/health${qs({ days })}`),
  probe: () => get<Record<string, unknown>>('/search/health'),
  operations: (days: 1 | 7 | 30, status?: string, kind?: string, correlation_id?: string) =>
    get<OperationsResponse>(`/operations${qs({ days, status, kind, correlation_id })}`),
  retry: (id: string) => post<{ ok: boolean }>(`/operations/${encodeURIComponent(id)}/retry`),
};
