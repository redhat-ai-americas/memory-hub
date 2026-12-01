import type { Scope } from './session';

export interface KnowledgeFact {
  text: string;
  memory_id: string;
  memory_ids: string[];
  similar: number;
  scope: Scope;
  weight: number;
  updated_at: string;
  stale: boolean;
  contradicted: number;
}

export interface KnowledgePage {
  subject: { kind: 'me' | 'project'; id: string; title: string };
  generated_at: string;
  rebuilt: boolean;
  truncated: boolean;
  source_count: number;
  last_source_change: string | null;
  summary: { facts: number; folded: number; sections: number; entities: number; open_questions: number; stale: number };
  highlights: KnowledgeFact[];
  sections: { title: string; facts: KnowledgeFact[] }[];
  entities: { id: string; name: string; type: string; count: number }[];
  recent: { memory_id: string; text: string; updated_at: string; change: 'new' | 'updated'; version: number }[];
  questions: { kind: 'contradiction'; memory_id: string; text: string; count: number }[];
  stale: KnowledgeFact[];
  changes: { since: string | null; added: { memory_id: string; text: string }[]; removed: { memory_id: string; text: string }[] } | null;
  scopes: Record<string, number>;
}

export interface KnowledgeIndexItem {
  kind: 'me' | 'project';
  id: string;
  title: string;
  source_count: number;
  generated_at: string | null;
  fresh: boolean;
  summary: KnowledgePage['summary'] | null;
  sections: string[];
}

export interface PackQuery {
  query: string;
  max_results: number;
  weight_threshold: number;
  project?: string | null;
}

export interface ContextPack {
  id: string;
  owner: string;
  name: string;
  description: string | null;
  pinned: string[];
  queries: PackQuery[];
  token_budget: number;
  visibility: 'private' | 'project';
  project: string | null;
  read_only: boolean;
  agents: string[];
  created_at: string;
  updated_at: string;
  last_render: { at: string; tokens: number; items: number } | null;
  mine: boolean;
  can_edit: boolean;
}

export interface PackRender {
  items: { id: string; stub: string; scope: Scope; text: string; source: string; tokens: number; weight: number }[];
  tokens: number;
  budget: number;
  over_budget: { id: string; stub: string; source: string; tokens: number }[];
  hidden: number;
  missing: number;
  markdown: string;
  rendered_at: string;
  as: string;
}

export interface ContextPackDetail extends ContextPack {
  render: PackRender;
  my_agents: string[];
}

export interface DocumentRow {
  id: string;
  owner: string;
  title: string;
  mime: string;
  size: number;
  version: number;
  project: string | null;
  created_at: string;
  updated_at: string;
  memories: number;
  changed: number;
  mine: boolean;
}

export interface DocumentDetail {
  id: string;
  owner: string;
  title: string;
  mime: string;
  body: string;
  version: number;
  project: string | null;
  created_at: string;
  updated_at: string;
  passages: { i: number; start: number; end: number; text: string; memories: string[] }[];
  links: { memory_id: string; start: number; end: number; status: 'ok' | 'moved' | 'changed' | 'deleted'; doc_version: number; stub: string; scope: Scope; is_current: boolean }[];
  mine: boolean;
}

/* Shared knowledge: published project, organizational and campaign records the viewer can read. */
export interface SharedKnowledgeRecord {
  id: string;
  memory_id: string;
  title: string;
  subtitle?: string | null;
  scope: Scope;
  scope_id: string | null;
  scope_label?: string | null;
  source: string;
  version: number;
  audience: string;
  relevant_until: string | null;
  updated_at: string;
}

export interface SharedKnowledgeResponse {
  items: SharedKnowledgeRecord[];
  total: number;
}
