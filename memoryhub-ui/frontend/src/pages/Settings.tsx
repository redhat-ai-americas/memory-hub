import React, { useEffect, useRef, useState } from 'react';
import { settingsApi } from '@/api/settings';
import { PageHeader, Tabs } from '@/components/Shell';
import { ErrorState, Icon, SkLines, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash } from '@/hooks/useHashRoute';
import type { SettingsResponse, TenantSettingsPatch, TenantSettingsValues } from '@/types';
import { errorMessage, fmtRelative } from '@/utils/format';

/**
 * Tenant settings (#734): one document per tenant, read by Core, MCP, auth and
 * the BFF (#766). Deployment values are shown read-only and say so. Settings
 * no component reads yet are shown read-only and marked "Not applied yet".
 * Every applied setting save is audited with old and new values.
 */
const SECTIONS = [
  { id: 'tenant', label: 'Tenant' },
  { id: 'people', label: 'Defaults for people' },
  { id: 'mcp', label: 'MCP endpoint' },
  { id: 'retrieval', label: 'Retrieval' },
  { id: 'governance', label: 'Isolation & governance' },
  { id: 'moderation', label: 'Moderation & compaction' },
  { id: 'audit', label: 'Audit & retention' },
  { id: 'quotas', label: 'Quotas & client policy' },
  { id: 'models', label: 'Models' },
] as const;

/** Stored values that no component applies yet (#766). */
export const NOT_APPLIED = new Set([
  'retrieval.rerank',
  'retrieval.cache_optimized_ordering',
  'retrieval.realtime_push',
  'governance.enterprise_approvers',
  'governance.hard_delete_two_person',
  'curation.keep_provenance',
  'curation.org_compaction_approval',
  'audit.read_detail',
  'audit.full_retention_days',
  'audit.mcp_profile',
  'audit.retention.admin_full_days',
  'audit.retention.admin_summary_days',
  'audit.retention.denied_full_days',
  'audit.retention.denied_summary_days',
  'audit.retention.purge_schedule',
  'quotas.revoke_stale_days',
]);

const FALLBACK_ZONES = ['UTC', 'Europe/Dublin', 'Europe/London', 'Europe/Berlin', 'America/New_York', 'America/Chicago', 'America/Los_Angeles', 'Asia/Tokyo', 'Asia/Singapore', 'Australia/Sydney'];
const zones = (current: string) => {
  const all = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.('timeZone') ?? FALLBACK_ZONES;
  return [...new Set(['UTC', ...all, current])];
};

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);

/** Only the leaves that changed, nested like the values: what PATCH needs. */
export const diff = (saved: unknown, edited: unknown): Record<string, unknown> | undefined => {
  if (!isObject(saved) || !isObject(edited)) return undefined;
  const out: Record<string, unknown> = {};
  for (const key of Object.keys(edited)) {
    const a = saved[key];
    const b = edited[key];
    if (isObject(a) && isObject(b)) {
      const sub = diff(a, b);
      if (sub) out[key] = sub;
    } else if (JSON.stringify(a) !== JSON.stringify(b)) out[key] = b;
  }
  return Object.keys(out).length ? out : undefined;
};

const Settings: React.FC = () => {
  const toast = useToast();
  const { data, error, loading, reload, setData } = useApi<SettingsResponse>(() => settingsApi.settings(), []);
  const [values, setValues] = useState<TenantSettingsValues | null>(null);
  const [busy, setBusy] = useState(false);
  const [active, setActive] = useState<string>('tenant');
  const refs = useRef<Record<string, HTMLElement | null>>({});
  // While a tab click scrolls, the cards it passes do not take over the active tab.
  const jumpingUntil = useRef(0);

  useEffect(() => {
    if (data) setValues(structuredClone(data.values));
  }, [data]);

  useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') return undefined;
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
        if (visible && Date.now() > jumpingUntil.current) setActive(visible.target.id.replace('set-', ''));
      },
      { rootMargin: '-120px 0px -60% 0px' },
    );
    Object.values(refs.current).forEach((el) => el && observer.observe(el));
    return () => observer.disconnect();
  }, [values !== null]);

  const change = data && values ? (diff(data.values, values) as TenantSettingsPatch | undefined) : undefined;
  const set = <S extends keyof TenantSettingsValues, K extends keyof TenantSettingsValues[S]>(section: S, key: K, value: TenantSettingsValues[S][K]) =>
    setValues((v) => (v ? { ...v, [section]: { ...v[section], [key]: value } } : v));
  const setRetention = <K extends keyof TenantSettingsValues['audit']['retention']>(key: K, value: TenantSettingsValues['audit']['retention'][K]) =>
    setValues((v) => (v ? { ...v, audit: { ...v.audit, retention: { ...v.audit.retention, [key]: value } } } : v));
  const setDefaults = (patch: Partial<TenantSettingsValues['user_defaults']>) =>
    setValues((v) => (v ? { ...v, user_defaults: { ...v.user_defaults, ...patch } } : v));

  const discard = () => data && setValues(structuredClone(data.values));
  const save = async () => {
    if (!change) return;
    setBusy(true);
    try {
      setData(await settingsApi.saveSettings(change));
      toast('Settings saved. The audit log records each old and new value.');
    } catch (e) {
      toast(errorMessage(e), 'err');
    } finally {
      setBusy(false);
    }
  };

  /** A number field's value: unchanged while the box is empty or not a number. */
  const num = (raw: string, current: number) => {
    const n = Number(raw.replace(/,/g, ''));
    return raw.trim() === '' || Number.isNaN(n) ? current : n;
  };
  const sec = (id: string) => (el: HTMLElement | null) => {
    refs.current[id] = el;
  };
  const jump = (id: string) => {
    jumpingUntil.current = Date.now() + 1000;
    refs.current[id]?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
    setActive(id);
  };

  return (
    <>
      <PageHeader
        title="Tenant settings"
        crumbs={[{ label: 'Tenant settings' }]}
        description="Settings this tenant controls. Deployment values are locked. Settings marked Not applied yet are read-only until their behavior is implemented."
        actions={
          <>
            {change && (
              <button type="button" className="btn bg" disabled={busy} onClick={discard}>
                Discard
              </button>
            )}
            <button type="button" className="btn bp" disabled={!change || busy} onClick={save}>
              {busy ? 'Saving…' : 'Save changes'}
            </button>
          </>
        }
        tabs={<Tabs label="Settings sections" value={active} onChange={(v) => jump(v)} tabs={SECTIONS.map((s) => ({ value: s.id, label: s.label }))} />}
      />
      <div className="body">
        {error && !data ? (
          <div className="card">
            <ErrorState error={error} onRetry={reload} />
          </div>
        ) : loading && !values ? (
          <div className="card">
            <SkLines lines={12} />
          </div>
        ) : (
          values &&
          data && (
            <>
              <div className="set-grid">
                <section className="card" id="set-tenant" ref={sec('tenant')} aria-labelledby="h-tenant">
                  <h2 data-h="3" id="h-tenant">
                    Tenant
                  </h2>
                  <Field id="org-name" label="Display name">
                    <input id="org-name" className="in" maxLength={200} value={values.organization.name} onChange={(e) => set('organization', 'name', e.target.value)} />
                  </Field>
                  <Field id="tid" label="Tenant ID" lock="Set by the deployment">
                    <input id="tid" className="in mono" value={data.tenant.tenant_id} readOnly disabled />
                  </Field>
                  <Field id="tz" label="Default time zone">
                    <select id="tz" className="in" value={values.organization.time_zone} onChange={(e) => set('organization', 'time_zone', e.target.value)}>
                      {zones(values.organization.time_zone).map((z) => (
                        <option key={z}>{z}</option>
                      ))}
                    </select>
                  </Field>
                  <Field id="org-mail" label="Contact email" hint="Leave empty for none">
                    <input
                      id="org-mail"
                      className="in"
                      type="email"
                      value={values.organization.contact_email ?? ''}
                      onChange={(e) => set('organization', 'contact_email', e.target.value.trim() ? e.target.value : null)}
                    />
                  </Field>
                </section>

                <section className="card" id="set-people" ref={sec('people')} aria-labelledby="h-people">
                  <h2 data-h="3" id="h-people">
                    Defaults for people
                  </h2>
                  <p className="sm muted" style={{ margin: 0 }}>
                    For people who have not saved their own preferences. People who saved keep their choices.
                  </p>
                  <Field id="ud-scope" label="Default scope">
                    <select
                      id="ud-scope"
                      className="in"
                      value={values.user_defaults.write.default_scope}
                      onChange={(e) =>
                        setDefaults({ write: { ...values.user_defaults.write, default_scope: e.target.value as TenantSettingsValues['user_defaults']['write']['default_scope'] } })
                      }
                    >
                      <option value="user">User — only the person</option>
                      <option value="project">Project</option>
                      <option value="campaign">Campaign</option>
                      <option value="role">Role</option>
                    </select>
                  </Field>
                  <Field id="ud-weight" label={`Default weight · ${values.user_defaults.write.default_weight.toFixed(2)}`} hint="Also used when an agent writes without a weight">
                    <input
                      id="ud-weight"
                      type="range"
                      min={0}
                      max={100}
                      value={Math.round(values.user_defaults.write.default_weight * 100)}
                      onChange={(e) => setDefaults({ write: { ...values.user_defaults.write, default_weight: Number(e.target.value) / 100 } })}
                    />
                  </Field>
                  <Field id="ud-tpl" label="What agents remember">
                    <select
                      id="ud-tpl"
                      className="in"
                      value={values.user_defaults.behavior_template}
                      onChange={(e) => setDefaults({ behavior_template: e.target.value as TenantSettingsValues['user_defaults']['behavior_template'] })}
                    >
                      <option value="balanced">Balanced</option>
                      <option value="conservative">Conservative</option>
                      <option value="proactive">Proactive</option>
                    </select>
                  </Field>
                  <Check label="Dreaming on" hint="Extract memories from agents' conversations" checked={values.user_defaults.dreaming_enabled} onChange={(v) => setDefaults({ dreaming_enabled: v })} />
                </section>

                <section className="card" id="set-mcp" ref={sec('mcp')} aria-labelledby="h-mcp">
                  <h2 data-h="3" id="h-mcp">
                    MCP endpoint
                  </h2>
                  <dl className="set-kv">
                    <dt>Public URL</dt>
                    <dd className="mono">{data.mcp.public_url || '—'}</dd>
                    <dt>In-cluster service</dt>
                    <dd className="mono">{data.mcp.internal_url || '—'}</dd>
                    <dt>Auth service</dt>
                    <dd className="mono" style={{ overflowWrap: 'anywhere' }}>
                      {data.tenant.auth_url || '—'}
                    </dd>
                  </dl>
                  <span className="hint set-lock" style={{ marginTop: 10 }}>
                    <Icon.Lock size={12} /> Set by the deployment
                  </span>
                  <Field id="prof" label="MCP tool profile" path="audit.mcp_profile" hint="Compact exposes the action tools; full exposes every tool">
                    <select id="prof" className="in" value={values.audit.mcp_profile} onChange={(e) => set('audit', 'mcp_profile', e.target.value as 'compact' | 'full')}>
                      <option value="compact">compact</option>
                      <option value="full">full</option>
                    </select>
                  </Field>
                </section>

                <section className="card" id="set-retrieval" ref={sec('retrieval')} aria-labelledby="h-retrieval">
                  <h2 data-h="3" id="h-retrieval">
                    Retrieval
                  </h2>
                  <p className="sm muted" style={{ margin: 0 }}>
                    Defaults for MCP search and the dashboard search when a call does not set them.
                  </p>
                  <div className="set-two">
                    <Field id="mr" label="Max results">
                      <input id="mr" className="in" type="number" min={1} max={200} value={values.retrieval.max_results} onChange={(e) => set('retrieval', 'max_results', num(e.target.value, values.retrieval.max_results))} />
                    </Field>
                    <Field id="tk" label="Max response tokens">
                      <input
                        id="tk"
                        className="in"
                        type="number"
                        min={100}
                        max={200000}
                        value={values.retrieval.max_response_tokens}
                        onChange={(e) => set('retrieval', 'max_response_tokens', num(e.target.value, values.retrieval.max_response_tokens))}
                      />
                    </Field>
                    <Field id="fw" label="Session focus weight">
                      <input
                        id="fw"
                        className="in"
                        type="number"
                        step="0.05"
                        min={0}
                        max={1}
                        value={values.retrieval.session_focus_weight}
                        onChange={(e) => set('retrieval', 'session_focus_weight', num(e.target.value, values.retrieval.session_focus_weight))}
                      />
                    </Field>
                    <Field id="st" label="Full-content threshold">
                      <input
                        id="st"
                        className="in"
                        type="number"
                        step="0.05"
                        min={0}
                        max={1}
                        value={values.retrieval.full_content_threshold}
                        onChange={(e) => set('retrieval', 'full_content_threshold', num(e.target.value, values.retrieval.full_content_threshold))}
                      />
                    </Field>
                  </div>
                  <Check label="Cross-encoder reranking" path="retrieval.rerank" checked={values.retrieval.rerank} onChange={(v) => set('retrieval', 'rerank', v)} />
                  <Check label="Cache-optimized ordering" path="retrieval.cache_optimized_ordering" checked={values.retrieval.cache_optimized_ordering} onChange={(v) => set('retrieval', 'cache_optimized_ordering', v)} />
                  <Check label="Real-time push to sessions" path="retrieval.realtime_push" checked={values.retrieval.realtime_push} onChange={(v) => set('retrieval', 'realtime_push', v)} />
                </section>

                <section className="card" id="set-governance" ref={sec('governance')} aria-labelledby="h-governance">
                  <h2 data-h="3" id="h-governance">
                    Isolation &amp; governance
                  </h2>
                  <Locked label="Project isolation" value="Set by the deployment" />
                  <Locked label="Role isolation" value="Set by the deployment" />
                  <Locked label="Admins read personal memory" value="Never · platform rule" />
                  <Field id="ct" label="Contradiction revision threshold" hint="Reports on a memory before its owner is asked to revise it">
                    <input
                      id="ct"
                      className="in"
                      type="number"
                      min={1}
                      max={100}
                      value={values.governance.contradiction_threshold}
                      onChange={(e) => set('governance', 'contradiction_threshold', num(e.target.value, values.governance.contradiction_threshold))}
                    />
                  </Field>
                  <Field id="ea" label="Enterprise approvers required" path="governance.enterprise_approvers" hint="Requesters can never approve their own request">
                    <input
                      id="ea"
                      className="in"
                      type="number"
                      min={1}
                      max={10}
                      value={values.governance.enterprise_approvers}
                      onChange={(e) => set('governance', 'enterprise_approvers', num(e.target.value, values.governance.enterprise_approvers))}
                    />
                  </Field>
                  <Check label="Hard delete needs a second admin" path="governance.hard_delete_two_person" checked={values.governance.hard_delete_two_person} onChange={(v) => set('governance', 'hard_delete_two_person', v)} />
                  <Check
                    label="Notify owners of review reads"
                    hint="A requester is told when a reviewer opens their request"
                    checked={values.governance.notify_review_reads}
                    onChange={(v) => set('governance', 'notify_review_reads', v)}
                  />
                </section>

                <section className="card" id="set-moderation" ref={sec('moderation')} aria-labelledby="h-moderation">
                  <h2 data-h="3" id="h-moderation">
                    Moderation &amp; compaction
                  </h2>
                  <Field id="aq" label="Auto-quarantine threshold" hint="Policy score at or above this quarantines a write">
                    <input
                      id="aq"
                      className="in"
                      type="number"
                      min={0}
                      max={1}
                      step={0.01}
                      value={values.curation.auto_quarantine_score}
                      onChange={(e) => set('curation', 'auto_quarantine_score', num(e.target.value, values.curation.auto_quarantine_score))}
                    />
                  </Field>
                  <Field id="cm" label="Compaction mode" path="curation.compaction">
                    <select
                      id="cm"
                      className="in"
                      value={values.curation.compaction === 'suggest' ? (values.curation.compaction_preview ? 'suggest_preview' : 'suggest') : values.curation.compaction}
                      onChange={(e) => {
                        const v = e.target.value;
                        setValues((s) =>
                          s ? { ...s, curation: { ...s.curation, compaction: v === 'suggest_preview' ? 'suggest' : (v as 'off' | 'suggest' | 'auto'), compaction_preview: v === 'suggest_preview' } } : s,
                        );
                      }}
                    >
                      <option value="off">Off</option>
                      <option value="suggest_preview">Suggest, preview required</option>
                      <option value="suggest">Suggest, no preview</option>
                      <option value="auto">Automatic</option>
                    </select>
                  </Field>
                  <Field id="ds" label="Dreaming schedule" path="curation.dreaming_schedule">
                    <select id="ds" className="in" value={values.curation.dreaming_schedule} onChange={(e) => set('curation', 'dreaming_schedule', e.target.value as TenantSettingsValues['curation']['dreaming_schedule'])}>
                      <option>Daily 06:00</option>
                      <option>Weekly 06:00</option>
                      <option>Manual</option>
                    </select>
                  </Field>
                  <div className="set-two">
                    <Field id="age" label="Review after · days" path="curation.age_trigger_days">
                      <input id="age" className="in" type="number" min={1} value={values.curation.age_trigger_days} onChange={(e) => set('curation', 'age_trigger_days', num(e.target.value, values.curation.age_trigger_days))} />
                    </Field>
                    <Field id="size" label="Review above · records" path="curation.size_trigger_records">
                      <input
                        id="size"
                        className="in"
                        type="number"
                        min={1}
                        value={values.curation.size_trigger_records}
                        onChange={(e) => set('curation', 'size_trigger_records', num(e.target.value, values.curation.size_trigger_records))}
                      />
                    </Field>
                  </div>
                  <Field id="prov" label="Keep provenance of compacted memories" path="curation.keep_provenance">
                    <select id="prov" className="in" value={values.curation.keep_provenance} onChange={(e) => set('curation', 'keep_provenance', e.target.value as 'always' | '90d' | 'never')}>
                      <option value="always">Always</option>
                      <option value="90d">90 days</option>
                      <option value="never">Never</option>
                    </select>
                  </Field>
                  <Check label="Org compaction needs approval" path="curation.org_compaction_approval" checked={values.curation.org_compaction_approval} onChange={(v) => set('curation', 'org_compaction_approval', v)} />
                  <a className="sm" href={buildHash('/curation')} style={{ display: 'inline-block', marginTop: 12 }}>
                    Curation rules →
                  </a>
                </section>

                <section className="card" id="set-audit" ref={sec('audit')} aria-labelledby="h-audit">
                  <h2 data-h="3" id="h-audit">
                    Audit &amp; retention
                  </h2>
                  <div className="set-two">
                    <Field id="sd" label="Activity window · days" hint="The longest period anyone's activity view covers">
                      <input
                        id="sd"
                        className="in"
                        type="number"
                        min={1}
                        max={3650}
                        value={values.audit.retention.summary_days}
                        onChange={(e) => setRetention('summary_days', num(e.target.value, values.audit.retention.summary_days))}
                      />
                    </Field>
                    <Field id="cr" label="Conversations kept · days" hint="For conversations started after the change">
                      <input
                        id="cr"
                        className="in"
                        type="number"
                        min={1}
                        max={3650}
                        value={values.audit.retention.conversation_days}
                        onChange={(e) => setRetention('conversation_days', num(e.target.value, values.audit.retention.conversation_days))}
                      />
                    </Field>
                  </div>
                  <Field id="rd" label="Read operation detail" path="audit.read_detail" hint="Writes and governance decisions are always logged in full">
                    <select id="rd" className="in" value={values.audit.read_detail} onChange={(e) => set('audit', 'read_detail', e.target.value as 'full' | 'summary' | 'sample')}>
                      <option value="full">full</option>
                      <option value="sample">sample 1/N</option>
                      <option value="summary">summary</option>
                    </select>
                  </Field>
                  <div className="set-two">
                    <Field id="far" label="Full detail · days" path="audit.full_retention_days">
                      <input id="far" className="in" type="number" min={1} value={values.audit.full_retention_days} onChange={(e) => set('audit', 'full_retention_days', num(e.target.value, values.audit.full_retention_days))} />
                    </Field>
                    <Field id="ps" label="Purge" path="audit.retention.purge_schedule">
                      <select id="ps" className="in" value={values.audit.retention.purge_schedule} onChange={(e) => setRetention('purge_schedule', e.target.value as 'daily' | 'weekly' | 'manual')}>
                        <option value="daily">daily</option>
                        <option value="weekly">weekly</option>
                        <option value="manual">manual</option>
                      </select>
                    </Field>
                    {(
                      [
                        ['admin_full_days', 'Admin events, full · days'],
                        ['admin_summary_days', 'Admin events, summary · days'],
                        ['denied_full_days', 'Denied events, full · days'],
                        ['denied_summary_days', 'Denied events, summary · days'],
                      ] as const
                    ).map(([key, label]) => (
                      <Field key={key} id={`rt-${key}`} label={label} path={`audit.retention.${key}`}>
                        <input
                          id={`rt-${key}`}
                          className="in"
                          type="number"
                          min={1}
                          value={values.audit.retention[key]}
                          onChange={(e) => setRetention(key, num(e.target.value, values.audit.retention[key]))}
                        />
                      </Field>
                    ))}
                  </div>
                </section>

                <section className="card" id="set-quotas" ref={sec('quotas')} aria-labelledby="h-quotas">
                  <h2 data-h="3" id="h-quotas">
                    Quotas &amp; client policy
                  </h2>
                  <div className="set-two">
                    <QuotaField id="tq" label="Tenant memory quota" value={values.quotas.tenant_memory_quota} onChange={(v) => set('quotas', 'tenant_memory_quota', v)} />
                    <QuotaField id="pq" label="Records per project" value={values.quotas.default_project_quota} onChange={(v) => set('quotas', 'default_project_quota', v)} />
                  </div>
                  <span className="hint">Counted in current top-level memories; a write past the quota is refused. Leave empty for no limit.</span>
                  <Field id="cmth" label="Allowed connection methods" hint="Applies when a key or client secret is issued or rotated">
                    <select id="cmth" className="in" value={values.quotas.connection_methods} onChange={(e) => set('quotas', 'connection_methods', e.target.value as TenantSettingsValues['quotas']['connection_methods'])}>
                      <option value="oauth_keys">OAuth 2.1 + API keys</option>
                      <option value="oauth">OAuth 2.1 only</option>
                      <option value="keys">API keys only</option>
                    </select>
                  </Field>
                  <div className="set-two">
                    <Field id="kl" label={`Key lifetime · max ${values.quotas.key_lifetime_max_days} d`} hint="For keys issued from now on">
                      <input
                        id="kl"
                        className="in"
                        type="number"
                        min={1}
                        max={values.quotas.key_lifetime_max_days}
                        value={values.quotas.key_lifetime_days}
                        onChange={(e) => set('quotas', 'key_lifetime_days', num(e.target.value, values.quotas.key_lifetime_days))}
                      />
                    </Field>
                    <Field id="klm" label="Longest key lifetime · days">
                      <input
                        id="klm"
                        className="in"
                        type="number"
                        min={1}
                        max={3650}
                        value={values.quotas.key_lifetime_max_days}
                        onChange={(e) => set('quotas', 'key_lifetime_max_days', num(e.target.value, values.quotas.key_lifetime_max_days))}
                      />
                    </Field>
                    <Field id="rs" label="Revoke stale after · days" path="quotas.revoke_stale_days">
                      <input id="rs" className="in" type="number" min={1} value={values.quotas.revoke_stale_days} onChange={(e) => set('quotas', 'revoke_stale_days', num(e.target.value, values.quotas.revoke_stale_days))} />
                    </Field>
                  </div>
                </section>

                <section className="card" id="set-models" ref={sec('models')} aria-labelledby="h-models">
                  <h2 data-h="3" id="h-models">
                    Models
                  </h2>
                  <dl className="set-kv">
                    <dt>Embedding</dt>
                    <dd className="mono" style={{ overflowWrap: 'anywhere' }}>
                      {data.models.embedding.url ?? 'Not configured'}
                    </dd>
                    <dt>Reranker</dt>
                    <dd className="mono" style={{ overflowWrap: 'anywhere' }}>
                      {data.models.reranker.url ?? 'Not configured'}
                    </dd>
                  </dl>
                  <span className="hint set-lock" style={{ marginTop: 10 }}>
                    <Icon.Lock size={12} /> Set by the deployment; model endpoints and their credentials never live in tenant settings
                  </span>
                </section>
              </div>
              <p className="sm muted" style={{ margin: 0 }}>
                {data.meta.persisted && data.meta.updated_at
                  ? `Last saved ${fmtRelative(data.meta.updated_at).toLowerCase()}${data.meta.updated_by ? ` by ${data.meta.updated_by}` : ''} · `
                  : 'Built-in defaults: nothing saved for this tenant yet · '}
                every change is recorded in the audit log with its old and new value.
              </p>
              {change && (
                <div className="savebar" role="status">
                  <span style={{ flex: 1 }}>You have unsaved changes.</span>
                  <button type="button" className="btn bg" onClick={discard}>
                    Discard
                  </button>
                  <button type="button" className="btn bp" disabled={busy} onClick={save}>
                    Save changes
                  </button>
                </div>
              )}
            </>
          )
        )}
      </div>
    </>
  );
};

const Pending: React.FC<{ path?: string }> = ({ path }) =>
  path && NOT_APPLIED.has(path) ? (
    <span className="lbl g" title="Read-only until a component applies this setting">
      Not applied yet
    </span>
  ) : null;

const Field: React.FC<{ id: string; label: string; hint?: string; lock?: string; path?: string; children: React.ReactNode }> = ({ id, label, hint, lock, path, children }) => (
  <div className="f set-f">
    <label htmlFor={id}>
      {label} <Pending path={path} />
    </label>
    {path && NOT_APPLIED.has(path) ? (
      <fieldset disabled style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>{children}</fieldset>
    ) : children}
    {lock ? (
      <span className="hint set-lock">
        <Icon.Lock size={12} /> {lock}
      </span>
    ) : (
      hint && <span className="hint">{hint}</span>
    )}
  </div>
);

const Check: React.FC<{ label: string; checked: boolean; hint?: string; path?: string; onChange: (v: boolean) => void }> = ({ label, checked, hint, path, onChange }) => (
  <label className="set-check">
    <span>
      <span>
        {label} <Pending path={path} />
      </span>
      {hint && <span className="hint">{hint}</span>}
    </span>
    <input type="checkbox" checked={checked} disabled={Boolean(path && NOT_APPLIED.has(path))} onChange={(e) => onChange(e.target.checked)} />
  </label>
);

const Locked: React.FC<{ label: string; value: string }> = ({ label, value }) => (
  <div className="set-check dis">
    <span>{label}</span>
    <span className="sm" style={{ display: 'inline-flex', gap: 6, alignItems: 'center', whiteSpace: 'nowrap' }}>
      <Icon.Lock size={13} />
      {value}
    </span>
  </div>
);

/** A record quota: empty means no limit. */
const QuotaField: React.FC<{ id: string; label: string; value: number | null; onChange: (v: number | null) => void }> = ({ id, label, value, onChange }) => (
  <Field id={id} label={label}>
    <input
      id={id}
      className="in"
      type="number"
      min={1}
      placeholder="No limit"
      value={value ?? ''}
      onChange={(e) => {
        const n = Number(e.target.value);
        onChange(e.target.value.trim() === '' || Number.isNaN(n) ? null : n);
      }}
    />
  </Field>
);

export default Settings;
