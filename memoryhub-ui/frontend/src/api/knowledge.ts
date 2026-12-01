import type {
  ContextPack, ContextPackDetail, DocumentDetail, DocumentRow, KnowledgeIndexItem,
  KnowledgePage, NavFeatures, PackQuery, SharedKnowledgeResponse,
} from '@/types';
import { BASE, del, enc, get, patch, post, put, qs } from './http';

/** Knowledge pages, text documents and context packs share one Core visibility policy. */
export const knowledgeApi = {
  myPrefs: () => get<{ prefs: { write: { default_scope: string; default_weight: number } } }>('/me/prefs'),
  navFeatures: () => get<NavFeatures>('/nav-features'),
  knowledge: () => get<{ items: KnowledgeIndexItem[] }>('/knowledge'),
  knowledgePage: (kind: 'me' | 'project', id: string, refresh = false) =>
    get<KnowledgePage>(`/knowledge/${enc(kind)}/${enc(id)}${qs({ refresh: refresh || undefined })}`),
  sharedKnowledge: (params: { q?: string; scope?: string; audience?: 'mine' | 'all';
    sort?: 'updated' | 'title' } = {}) =>
    get<SharedKnowledgeResponse>(`/knowledge/shared${qs(params)}`),
  documents: () => get<{ items: DocumentRow[] }>('/documents'),
  document: (id: string) => get<DocumentDetail>(`/documents/${enc(id)}`),
  createDocument: (body: { title: string; body: string; mime?: string; project?: string | null }) =>
    post<{ id: string }>('/documents', body),
  updateDocument: (id: string, body: { title?: string; body?: string }) =>
    put<{ reprocessed: { ok: number; moved: number; changed: number } | null }>(`/documents/${enc(id)}`, body),
  deleteDocument: (id: string) => del<void>(`/documents/${enc(id)}`),
  memoriesFromDocument: (id: string, body: { spans: { start: number; end: number; content?: string }[];
    scope: string; scope_id?: string; weight: number; domains?: string[]; version: number }) =>
    post<{ created: string[]; failed: { start: number; detail: string }[] }>(`/documents/${enc(id)}/memories`, body),
  packs: () => get<{ items: ContextPack[] }>('/context-packs'),
  pack: (id: string) => get<ContextPackDetail>(`/context-packs/${enc(id)}`),
  packMarkdownUrl: (id: string) => `${BASE}/context-packs/${enc(id)}/markdown`,
  createPack: (body: { name: string; description?: string; pinned?: string[];
    queries?: PackQuery[]; token_budget?: number }) => post<{ id: string }>('/context-packs', body),
  updatePack: (id: string, body: Partial<Omit<ContextPack, 'id' | 'owner' | 'created_at' |
    'updated_at' | 'last_render' | 'mine' | 'can_edit'>>) => patch<{ ok: boolean }>(`/context-packs/${enc(id)}`, body),
  deletePack: (id: string) => del<void>(`/context-packs/${enc(id)}`),
};
