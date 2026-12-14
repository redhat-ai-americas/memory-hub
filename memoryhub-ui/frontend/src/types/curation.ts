/** GET /api/rules/{id}/history. */
export interface RuleVersion {
  id: string;
  version: number;
  is_current: boolean;
  name: string;
  edited_by: string | null;
  created_at: string;
}

export interface CurationRule {
  id: string;
  name: string;
  description: string | null;
  trigger: string;
  tier: 'regex' | 'embedding' | string;
  config: Record<string, unknown>;
  action: string;
  scope_filter: string | null;
  layer: 'system' | 'organizational' | 'user' | string;
  owner_id: string | null;
  override: boolean;
  enabled: boolean;
  priority: number;
  version: number;
  is_current: boolean;
  previous_version_id: string | null;
  edited_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface RulePayload {
  name?: string;
  description?: string | null;
  trigger?: string;
  tier?: string;
  config?: Record<string, unknown>;
  action?: string;
  scope_filter?: string | null;
  layer?: string;
  owner_id?: string | null;
  override?: boolean;
  enabled?: boolean;
  priority?: number;
  edited_by?: string;
}

export interface RuleTestResult {
  matched: boolean;
  action: string;
  matches?: { text?: string; col?: number; line?: number; name?: string; detail?: string }[];
  score?: number;
  threshold?: number;
}

export interface CurationPolicy {
  dreaming_schedule: string;
  age_trigger_days: number;
  size_trigger_records: number;
  auto_quarantine_score: number;
  compaction: 'off' | 'suggest' | 'auto';
  compaction_preview: boolean;
  keep_provenance: 'always' | '90d' | 'never';
  org_compaction_approval: boolean;
  personal_suggestions?: { suggestions: number; owners: number };
}
