import type { Scope } from './session';

export type EntityType = 'person' | 'organization' | 'location' | 'object' | 'event';

export interface EntityRow {
  id: string;
  name: string;
  entity_type: EntityType | string;
  aliases: string[];
  memory_count: number;
  projects: string[];
  created_at: string | null;
  last_seen: string | null;
}

export interface EntitiesResponse {
  items: EntityRow[];
  total: number;
  page: number;
  per_page: number;
  has_more: boolean;
  counts: { all: number; person: number; organization: number; location: number; object: number; event: number };
}

export interface EntityRef {
  id: string;
  name: string;
  type: string;
}

export interface EntityMemory {
  id: string;
  stub: string;
  scope: Scope;
  scope_id: string | null;
  owner_id: string;
  weight: number;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface EntityDetail {
  /** Rename and merge would be allowed: you own the entity and can write every memory that mentions it. */
  can_edit?: boolean;
  id: string;
  name: string;
  entity_type: string;
  aliases: string[];
  created_at: string;
  memory_count: number;
  hidden_mentions: number;
  first_seen: string | null;
  last_seen: string | null;
  scopes: Record<string, number>;
  writers: { value: string; count: number }[];
  projects: { value: string; count: number }[];
  months: { month: string; count: number }[];
  co_mentions: { id: string; name: string; type: string; count: number }[];
  memories: EntityMemory[];
}

export interface EntityMergePreview {
  source: { id: string; name: string; entity_type: string; aliases: string[] };
  target: { id: string; name: string; entity_type: string; aliases: string[] };
  moving: number;
  both: number;
  staying: number;
  aliases_after: string[];
  source_removed: boolean;
  memories: { id: string; stub: string; scope: Scope }[];
  dry_run: boolean;
}
