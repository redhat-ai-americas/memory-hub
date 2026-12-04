/**
 * Tenant settings (#734) mock, shaped like `GET/PATCH /api/admin/settings` in
 * memoryhub-ui/backend/src/prefs_adapter.py and the validation in
 * memoryhub_core.services.user_prefs (#763, #766). It keeps state for one page
 * and applies the rules the page depends on: platform admins only (403 for
 * users), PATCH merges a partial document and refuses unknown keys or invalid
 * values (422) without saving, and a save records who and when.
 */
import { reply, type BffFixture, type Role } from './fixtures';

export const BUILTIN = {
  organization: { name: '', contact_email: null as string | null, time_zone: 'UTC' },
  user_defaults: { write: { default_scope: 'user', default_weight: 0.7 }, behavior_template: 'balanced', dreaming_enabled: true },
  retrieval: { max_results: 10, max_response_tokens: 4000, session_focus_weight: 0.4, full_content_threshold: 0.8, rerank: true, cache_optimized_ordering: true, realtime_push: true },
  governance: { project_isolation: true, role_isolation: true, contradiction_threshold: 5, enterprise_approvers: 1, hard_delete_two_person: true, notify_review_reads: true },
  curation: {
    dreaming_schedule: 'Daily 06:00',
    age_trigger_days: 90,
    size_trigger_records: 5000,
    auto_quarantine_score: 0.9,
    compaction: 'suggest',
    compaction_preview: true,
    keep_provenance: 'always',
    org_compaction_approval: true,
  },
  audit: {
    read_detail: 'summary',
    full_retention_days: 90,
    mcp_profile: 'compact',
    retention: { admin_full_days: 90, admin_summary_days: 365, summary_days: 365, denied_full_days: 30, denied_summary_days: 90, conversation_days: 90, purge_schedule: 'daily' },
  },
  quotas: { tenant_memory_quota: null as number | null, default_project_quota: null as number | null, connection_methods: 'oauth_keys', key_lifetime_days: 90, key_lifetime_max_days: 365, revoke_stale_days: 30 },
};

type Doc = Record<string, unknown>;
const isObject = (v: unknown): v is Doc => typeof v === 'object' && v !== null && !Array.isArray(v);
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v)) as T;

const unknownKey = (patch: unknown, shape: unknown, where = ''): string | null => {
  if (!isObject(patch)) return null;
  for (const [key, value] of Object.entries(patch)) {
    if (!isObject(shape) || !(key in shape)) return `Unknown setting: ${where}${key}`;
    const nested = unknownKey(value, shape[key], `${where}${key}.`);
    if (nested) return nested;
  }
  return null;
};

const merge = (base: Doc, patch: Doc): Doc => {
  const out = clone(base);
  for (const [key, value] of Object.entries(patch)) out[key] = isObject(value) && isObject(out[key]) ? merge(out[key] as Doc, value) : value;
  return out;
};

const invalid = (doc: typeof BUILTIN): string | null => {
  const r = doc.retrieval;
  if (!Number.isInteger(r.max_results) || r.max_results < 1 || r.max_results > 200) return 'retrieval.max_results must be an integer from 1 to 200';
  if (r.session_focus_weight < 0 || r.session_focus_weight > 1) return 'retrieval.session_focus_weight must be a number from 0 to 1';
  const q = doc.quotas;
  if (q.key_lifetime_days < 1 || q.key_lifetime_days > q.key_lifetime_max_days) return `quotas.key_lifetime_days must be an integer from 1 to ${q.key_lifetime_max_days}`;
  if (doc.organization.contact_email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(doc.organization.contact_email)) return 'organization.contact_email must be an email address';
  return null;
};

export function createSettingsMock(role: Role, { saved = false }: { saved?: boolean } = {}) {
  let values = clone(BUILTIN);
  let meta = { updated_at: null as string | null, updated_by: null as string | null, persisted: false };
  if (saved) {
    values.organization.name = 'Lumen Robotics';
    meta = { updated_at: new Date(Date.now() - 3 * 86_400_000).toISOString(), updated_by: 'dosei', persisted: true };
  }
  /** Every accepted PATCH body, for specs to assert. */
  const patches: unknown[] = [];
  const body = () => ({
    values,
    meta,
    platform: { tenant_id: 'lumen-eng', mcp_public_url: 'https://mcp.apps.example.test/mcp/', auth_url: 'https://auth.apps.example.test' },
    models: { embedding: { url: 'http://embedding.models.svc:8080/embed' }, reranker: { url: null } },
    mcp: { public_url: 'https://mcp.apps.example.test/mcp/', internal_url: 'http://memory-hub-mcp.memoryhub.svc:8080/mcp/' },
    tenant: { tenant_id: 'lumen-eng', auth_url: 'https://auth.apps.example.test', cluster_domain: null },
  });
  const fixture: BffFixture = {
    routes: [
      ['GET', /^\/api\/admin\/settings$/],
      ['PATCH', /^\/api\/admin\/settings$/],
    ],
    respond: (r, method, _path, _url, raw) => {
      if (r !== 'admin') return reply(403, { detail: 'Only platform admins manage tenant settings' });
      if (method === 'GET') return body();
      const patch = (raw ?? {}) as Doc;
      const problem = unknownKey(patch, BUILTIN);
      if (problem) return reply(422, { detail: problem });
      const next = merge(values as unknown as Doc, patch) as unknown as typeof BUILTIN;
      const bad = invalid(next);
      if (bad) return reply(422, { detail: bad });
      patches.push(patch);
      values = next;
      meta = { updated_at: new Date().toISOString(), updated_by: 'dosei', persisted: true };
      return body();
    },
  };
  return { fixture, patches };
}

export default function settingsFixture(role: Role): BffFixture {
  return createSettingsMock(role).fixture;
}
