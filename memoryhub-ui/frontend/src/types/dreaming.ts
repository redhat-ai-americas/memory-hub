export type DreamKind = 'duplicates' | 'connections' | 'fading' | 'contradictions' | 'themes';

export interface DreamInsight {
  id: string;
  kind: DreamKind;
  title: string;
  detail: string;
  memories: { id: string; stub: string; scope: string; owner_id: string; weight: number; version: number; updated_at: string | null }[];
  action: { type: 'merge' | 'link' | 'fade' | 'review' | 'consolidate'; [k: string]: unknown };
  confidence: number | null;
  status: 'proposed' | 'accepted' | 'dismissed';
  result?: string;
  auto?: boolean;
}

export interface DreamSettings {
  schedule: 'nightly' | 'weekly' | 'off';
  window: string;
  auto: { connections: boolean; fading: boolean };
  kinds: Record<DreamKind, boolean>;
}

export interface DreamReport {
  id: string;
  started_at: string;
  duration_ms: number;
  trigger: string;
  reviewed: number;
  insights: DreamInsight[];
  counts: Partial<Record<DreamKind, number>>;
}

export interface DreamsResponse {
  settings: DreamSettings;
  last: DreamReport | null;
  history: {
    id: string;
    started_at: string;
    duration_ms: number;
    trigger: string;
    reviewed: number;
    counts: Partial<Record<DreamKind, number>>;
    accepted: number;
    dismissed: number;
    total: number;
  }[];
}
