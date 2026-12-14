import type { CurationPolicy } from './curation';
import type { HealthItem } from './overview';
import type { SetupPayload, SignupMode } from './session';

export interface TenantSettingsValues {
  retrieval: {
    max_results: number;
    max_response_tokens: number;
    session_focus_weight: number;
    full_content_threshold: number;
    rerank: boolean;
    cache_optimized_ordering: boolean;
    realtime_push: boolean;
  };
  governance: {
    project_isolation: boolean;
    role_isolation: boolean;
    contradiction_threshold: number;
    enterprise_approvers: number;
    /** Optional, newer servers. */
    hard_delete_two_person?: boolean;
    notify_review_reads?: boolean;
  };
  audit: {
    read_detail: 'full' | 'summary' | 'sample';
    full_retention_days: number;
    mcp_profile: 'compact' | 'full';
    /** Optional, newer servers: per-record-type retention, global ceilings and storage stats. */
    retention?: AuditRetention;
  };
  organization: { name: string; contact_email: string; time_zone?: string };
  signup: { mode: SignupMode; allowed_domains: string[]; require_approval: boolean };
  privacy: SetupPayload['privacy'];
  security: SetupPayload['security'];
  /** Optional, newer servers: tenant dreaming & compaction policy. */
  curation?: CurationPolicy;
  /** Optional, newer servers: quotas and client policy (the tenant quota itself is set by a Super Admin). */
  quotas?: TenantQuotas;
}

export interface TenantQuotas {
  tenant_memory_quota?: number | null;
  default_project_quota?: number | null;
  connection_methods?: 'oauth_keys' | 'oauth' | 'keys';
  key_lifetime_days?: number;
  key_lifetime_max_days?: number;
  revoke_stale_days?: number;
}

export interface AuditRetention {
  admin_full_days?: number;
  admin_summary_days?: number;
  summary_days?: number;
  denied_full_days?: number;
  denied_summary_days?: number;
  conversation_days?: number;
  purge_schedule?: string;
  reason?: string;
  /** [full detail, summary] ceilings in days, set in Global policies. */
  ceilings?: { admin: [number, number]; data: [number, number]; denied: [number, number]; conversations: [number, number] };
  stats?: Record<string, { stored?: number; oldest?: string }>;
}

export interface SettingsResponse {
  values: TenantSettingsValues;
  meta: { updated_at: string | null; updated_by: string | null; persisted: boolean };
  models: {
    embedding: Partial<HealthItem> & { url: string | null };
    reranker: Partial<HealthItem> & { url: string | null };
  };
  mcp: Partial<HealthItem> & { public_url: string; internal_url: string };
  services?: { valkey?: Partial<HealthItem> & { status?: string } };
  tenant: { tenant_id: string; auth_url: string; cluster_domain: string | null };
}
