/**
 * Tenant settings (#734), shaped like memoryhub-ui/backend/src/prefs_adapter.py
 * and memoryhub_core.services.user_prefs (#763, #766): `GET/PATCH
 * /api/admin/settings`. PATCH takes any subset of `values` and refuses unknown
 * keys; deployment values (`platform`, `mcp`, `models`, `tenant`) are read-only.
 */

export interface TenantUserDefaults {
  write: { default_scope: 'user' | 'project' | 'campaign' | 'role'; default_weight: number };
  behavior_template: 'balanced' | 'conservative' | 'proactive';
  dreaming_enabled: boolean;
}

export interface TenantSettingsValues {
  organization: { name: string; contact_email: string | null; time_zone: string };
  /** What people who saved no preferences get. */
  user_defaults: TenantUserDefaults;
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
    hard_delete_two_person: boolean;
    notify_review_reads: boolean;
  };
  curation: {
    dreaming_schedule: 'Daily 06:00' | 'Weekly 06:00' | 'Manual';
    age_trigger_days: number;
    size_trigger_records: number;
    auto_quarantine_score: number;
    compaction: 'off' | 'suggest' | 'auto';
    compaction_preview: boolean;
    keep_provenance: 'always' | '90d' | 'never';
    org_compaction_approval: boolean;
  };
  audit: {
    read_detail: 'full' | 'summary' | 'sample';
    full_retention_days: number;
    mcp_profile: 'compact' | 'full';
    retention: {
      admin_full_days: number;
      admin_summary_days: number;
      summary_days: number;
      denied_full_days: number;
      denied_summary_days: number;
      conversation_days: number;
      purge_schedule: 'daily' | 'weekly' | 'manual';
    };
  };
  quotas: {
    tenant_memory_quota: number | null;
    default_project_quota: number | null;
    connection_methods: 'oauth_keys' | 'oauth' | 'keys';
    key_lifetime_days: number;
    key_lifetime_max_days: number;
    revoke_stale_days: number;
  };
}

/** Any subset of the values, nested the same way. */
export type TenantSettingsPatch = {
  [S in keyof TenantSettingsValues]?: Partial<{ [K in keyof TenantSettingsValues[S]]: unknown }>;
};

export interface SettingsResponse {
  values: TenantSettingsValues;
  meta: { updated_at: string | null; updated_by: string | null; persisted: boolean };
  platform: { tenant_id: string; mcp_public_url: string; auth_url: string };
  models: { embedding: { url: string | null }; reranker: { url: string | null } };
  mcp: { public_url: string; internal_url: string };
  tenant: { tenant_id: string; auth_url: string; cluster_domain: string | null };
}
