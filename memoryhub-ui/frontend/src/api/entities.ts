import type { EntitiesResponse, EntityDetail, EntityMergePreview, EntityType } from '@/types';
import { enc, get, patch, post, qs } from './http';

/** Entities (users only). */
export const entitiesApi = {
  entities: (params: { q?: string; type?: EntityType | 'all'; project?: string; page?: number; per_page?: number } = {}) =>
    get<EntitiesResponse>(`/entities${qs(params)}`),
  entity: (id: string) => get<EntityDetail>(`/entities/${enc(id)}`),
  updateEntity: (id: string, changes: { name?: string; entity_type?: EntityType; aliases?: string[] }) =>
    patch<{ id: string; name: string; entity_type: string; aliases: string[] }>(`/entities/${enc(id)}`, changes),
  mergeEntity: (id: string, into: string, dryRun: boolean) =>
    post<EntityMergePreview>(`/entities/${enc(id)}/merge`, { into, dry_run: dryRun }),
};
