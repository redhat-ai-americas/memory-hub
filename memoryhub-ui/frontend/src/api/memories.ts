import type {
  BrowseParams,
  BrowseResponse,
  SavedBrowseQuery,
  MemoryContext,
  MemoryAccessLog,
  MemoryRecord,
  MemorySource,
  MemoryUsage,
  MemoryVersion,
  MemoryVersionsPage,
  TimelineParams,
  TimelineResponse,
  TimelinePointsParams,
  TimelinePointsResponse,
} from '@/types';
import { BASE, del, enc, get, patch, post, qs } from './http';

/** Memories. */
export const memoriesApi = {
  browse: (params: BrowseParams) => get<BrowseResponse>(`/memories/browse${qs(params as Record<string, unknown>)}`),
  savedBrowseQueries: () => get<{ items: SavedBrowseQuery[] }>('/browse/saved-queries'),
  saveBrowseQuery: (name: string, filters: SavedBrowseQuery['filters']) =>
    post<SavedBrowseQuery>('/browse/saved-queries', { name, filters }),
  renameBrowseQuery: (id: string, name: string) =>
    patch<SavedBrowseQuery>(`/browse/saved-queries/${enc(id)}`, { name }),
  deleteBrowseQuery: (id: string) => del<void>(`/browse/saved-queries/${enc(id)}`),
  /** The browse selection counted per day, week or month; same filters as browse. */
  timeline: (params: TimelineParams) => get<TimelineResponse>(`/memories/timeline${qs(params as Record<string, unknown>)}`),
  timelinePoints: (params: TimelinePointsParams) =>
    get<TimelinePointsResponse>(`/memories/timeline/points${qs(params as Record<string, unknown>)}`),
  /** Paged version chain with weight and writer per version, newest first. */
  memoryVersions: (id: string, page: { offset?: number; limit?: number } = {}) =>
    get<MemoryVersionsPage>(`/memory/${enc(id)}/versions${qs(page)}`),
  /** A moderator asks a second moderator to remove a memory for good (409 when one is already open). */
  requestHardDelete: (id: string, reason: string) =>
    post<{ id: string; kind: 'hard_delete'; state: string }>(`/memory/${enc(id)}/hard-delete-request`, { reason }),
  /** The author asks a moderator to bring back a quarantined or deleted memory (My requests; 409 when already asked). */
  requestRestore: (id: string, reason?: string) =>
    post<{ id: string; state: string }>('/me/requests', { kind: 'restore', memory_id: id, reason: reason || undefined }),
  /** Ask reviewers to promote a memory: a personal one into a project, a project one to the organization. */
  requestPromotion: (id: string, body: { target_scope: string; project?: string; reason?: string }) =>
    post<{ id: string; state: string }>('/me/requests', { kind: 'promotion', memory_id: id, ...body }),
  memory: (id: string) => get<MemoryRecord>(`/memory/${enc(id)}`),
  memoryHistory: (id: string) => get<MemoryVersion[]>(`/memory/${enc(id)}/history`),
  /** Memory page: record, versions, branches, links, reports and similar memories, each checked for access. */
  memoryContext: (id: string) => get<MemoryContext>(`/memory/${enc(id)}/context`),
  memoryAccessLog: (id: string, page = 1, days = 30) =>
    get<MemoryAccessLog>(`/memory/${enc(id)}/access-log${qs({ page, days })}`),
  memoryUsage: (id: string, days = 30) => get<MemoryUsage>(`/memory/${enc(id)}/usage${qs({ days })}`),
  memorySource: (id: string) => get<MemorySource>(`/memory/${enc(id)}/source`),
  /** User: JSONL with content; admin: CSV metadata only. Same filters as browse. */
  exportUrl: (params: BrowseParams = {}) => `${BASE}/memories/export${qs(params as Record<string, unknown>)}`,
  writeMemory: (body: {
    content: string;
    scope: 'user' | 'project' | 'organizational';
    weight?: number;
    owner_id?: string;
    scope_id?: string;
    domains?: string[];
  }) => post<{ id: string }>('/memories', body),
  newVersion: (id: string, body: { content?: string; weight?: number; domains?: string[]; metadata?: Record<string, unknown> }) =>
    post<{ id: string; version: number }>(`/memory/${enc(id)}/versions`, body),
  addBranch: (id: string, body: { branch_type: 'rationale' | 'provenance' | 'evidence' | 'description'; content: string }) =>
    post<{ id: string }>(`/memory/${enc(id)}/branches`, body),
  reportContradiction: (id: string, body: { observed_behavior: string; confidence: number }) =>
    post<{ unresolved: number }>(`/memory/${enc(id)}/contradictions`, body),
  createRelationship: (body: { source_id: string; target_id: string; relationship_type: 'related_to' | 'derived_from' | 'supersedes' | 'conflicts_with' }) =>
    post<{ id: string }>('/relationships', body),
  deleteMemory: (id: string) => del<void>(`/memory/${enc(id)}`),
  /**
   * Several memories in one transaction: delete (authors, project admins), relate
   * (both ends writable), and for admins quarantine / restore from quarantine.
   */
  bulk: (body: {
    action: 'quarantine' | 'restore' | 'delete' | 'relate' | 'weight';
    ids: string[];
    reason?: string;
    weight?: number;
    relationship_type?: 'related_to' | 'derived_from' | 'supersedes' | 'conflicts_with';
    target_id?: string;
  }) => post<{ done: (string | { id: string; version_id: string })[]; errors: { id: string; code?: string; detail?: string }[] }>('/memories/bulk', body),
};
