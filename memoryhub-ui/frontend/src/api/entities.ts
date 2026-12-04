import type { EntitiesResponse, EntityDetail, EntityMergePreview, EntityType } from '@/types';
import { enc, get, patch, post, qs } from './http';

/** Entities (users only). */
export const entitiesApi = {
  entities: (params: { q?: string; type?: EntityType | 'all'; project?: string; page?: number; per_page?: number } = {}) =>
    get<EntitiesResponse>(`/entities${qs(params)}`),
  entity: (id: string) => get<EntityDetail>(`/entities/${enc(id)}`),
  /** Only the name can change; type and aliases are fixed by extraction. */
  renameEntity: (id: string, name: string) =>
    patch<{ id: string; name: string; entity_type: string; aliases: string[] }>(`/entities/${enc(id)}`, { name }),
  mergeEntity: (id: string, into: string, dryRun: boolean) =>
    post<EntityMergePreview>(`/entities/${enc(id)}/merge`, { into, dry_run: dryRun }),
};
