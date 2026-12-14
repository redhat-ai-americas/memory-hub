import React, { useState } from 'react';
import { Seg } from '@/components/ui';
import type { SearchServiceHealth } from '@/types/search';
import { SEARCH_MAX_RESULTS } from '@/types/search';
import { EntityFocusSelect } from './EntityFocusSelect';
import { splitList, TOGGLABLE, type SearchForm } from './model';

/** Comma-separated list input that keeps what the person typed while editing. */
const ListInput: React.FC<{ id: string; value: string[] | undefined; onChange: (v: string[]) => void; placeholder?: string }> = ({
  id,
  value,
  onChange,
  placeholder,
}) => {
  const [draft, setDraft] = useState((value ?? []).join(', '));
  return (
    <input
      id={id}
      className="in"
      value={draft}
      placeholder={placeholder}
      onChange={(e) => {
        setDraft(e.target.value);
        onChange(splitList(e.target.value));
      }}
    />
  );
};

const Range: React.FC<{ id: string; label: string; value: number; onChange: (v: number) => void; hint?: string; disabled?: boolean }> = ({
  id,
  label,
  value,
  onChange,
  hint,
  disabled,
}) => (
  <div className="f">
    <label htmlFor={id}>
      {label} · {value.toFixed(2)}
    </label>
    <input id={id} type="range" min={0} max={100} disabled={disabled} value={Math.round(value * 100)} onChange={(e) => onChange(Number(e.target.value) / 100)} />
    {hint && <span className="hint">{hint}</span>}
  </div>
);

export const SearchFormPanel: React.FC<{
  form: SearchForm;
  set: <K extends keyof SearchForm>(k: K, v: SearchForm[K]) => void;
  onRun: () => void;
  running: boolean;
  standby: boolean;
  role: string;
  username?: string;
  ownerFilter: boolean;
  identities: { id: string; label: string }[];
  projects: string[];
  health: SearchServiceHealth | null;
}> = ({ form, set, onRun, running, standby, role, username, ownerFilter, identities, projects, health }) => {
  const focused = Boolean(form.focus?.trim());
  const toggleSignal = (key: (typeof TOGGLABLE)[number]['key'], on: boolean) =>
    set('disabled_signals', on ? form.disabled_signals.filter((x) => x !== key) : [...form.disabled_signals, key]);
  return (
    <form
      className="card"
      style={{ flex: '1 1 320px', display: 'flex', flexDirection: 'column', gap: 18 }}
      onSubmit={(e) => {
        e.preventDefault();
        onRun();
      }}
    >
      <h2 data-h="3">Query</h2>
      <div className="f">
        <label htmlFor="q">Query</label>
        <textarea id="q" className="in" required value={form.query} onChange={(e) => set('query', e.target.value)} placeholder="how should I run containers locally for this repo?" />
      </div>

      <h2 data-h="3">Filters</h2>
      <div className="f">
        <label htmlFor="sc">Scope</label>
        <select id="sc" className="in" value={form.scope ?? ''} onChange={(e) => set('scope', (e.target.value || undefined) as SearchForm['scope'])}>
          <option value="">All scopes you can read</option>
          {role === 'user' && <option value="user">Personal</option>}
          <option value="project">Project</option>
          <option value="campaign">Campaign</option>
          <option value="role">Role</option>
          <option value="organizational">Organizational</option>
          <option value="enterprise">Enterprise</option>
        </select>
      </div>
      <div className="f">
        <label htmlFor="pj">Project context</label>
        <input id="pj" className="in" list="project-list" value={form.project ?? ''} onChange={(e) => set('project', e.target.value)} placeholder="Any project you belong to" />
        <datalist id="project-list">
          {projects.map((p) => (
            <option key={p} value={p} />
          ))}
        </datalist>
        <span className="hint">Like an agent’s project_id: project memories come only from this project, campaign memories from its campaigns.</span>
      </div>
      {ownerFilter && (
        <div className="f">
          <label htmlFor="as">Written by (owner)</label>
          <input id="as" className="in" list="identity-list" value={form.identity ?? ''} onChange={(e) => set('identity', e.target.value)} placeholder="Any owner" />
          <datalist id="identity-list">
            {identities.map((i) => (
              <option key={i.id} value={i.id}>
                {i.label}
              </option>
            ))}
          </datalist>
          <span className="hint">
            Keeps only memories owned by this identity{role === 'user' ? ' (you or one of your agents)' : ''}. The search itself always runs as {username ?? 'you'}, within your access.
          </span>
        </div>
      )}
      <div className="f">
        <label htmlFor="dm">Domains</label>
        <ListInput id="dm" value={form.domains} onChange={(v) => set('domains', v)} placeholder="robotics, firmware" />
        <span className="hint">Boosts memories tagged with these domains; never a filter.</span>
      </div>
      <div className="f">
        <label htmlFor="en">Entities</label>
        <ListInput id="en" value={form.entities} onChange={(v) => set('entities', v)} placeholder="Atlas gripper" />
        <span className="hint">Keeps memories that mention these entities.</span>
      </div>
      <div className="f">
        <label htmlFor="ct">Content type</label>
        <select id="ct" className="in" value={form.content_type ?? ''} onChange={(e) => set('content_type', (e.target.value || undefined) as SearchForm['content_type'])}>
          <option value="">Any</option>
          <option value="experiential">experiential</option>
          <option value="knowledge">knowledge</option>
          <option value="behavioral">behavioral</option>
          <option value="procedural">procedural</option>
        </select>
      </div>
      <div className="row-wrap" style={{ gap: 12 }}>
        <div className="f" style={{ flex: '1 1 120px' }}>
          <label htmlFor="src">Source</label>
          <input id="src" className="in" value={form.source ?? ''} onChange={(e) => set('source', e.target.value)} placeholder="Any" />
        </div>
        <div className="f" style={{ flex: '1 1 120px' }}>
          <label htmlFor="xsrc">Exclude source</label>
          <input id="xsrc" className="in" value={form.exclude_source ?? ''} onChange={(e) => set('exclude_source', e.target.value)} placeholder="None" />
        </div>
      </div>
      <div className="f">
        <label htmlFor="ts">Temporal status</label>
        <select id="ts" className="in" value={form.temporal_status ?? ''} onChange={(e) => set('temporal_status', (e.target.value || undefined) as SearchForm['temporal_status'])}>
          <option value="">Default (as search_memory)</option>
          <option value="current">Current</option>
          <option value="expiring_soon">Expiring soon</option>
          <option value="expired">Expired</option>
          <option value="all">All</option>
        </select>
      </div>
      <label className="swrow">
        <span>Current versions only</span>
        <input type="checkbox" checked={form.current_only} onChange={(e) => set('current_only', e.target.checked)} />
      </label>
      <Range id="wt" label="Weight threshold" value={form.weight_threshold} onChange={(v) => set('weight_threshold', v)} hint="Results below this weight come back as stubs, not full content." />

      <h2 data-h="3">Ranking</h2>
      <div className="f">
        <span className="lbl-t" id="fo-l">
          Session focus
        </span>
        {role === 'user' ? (
          <EntityFocusSelect value={form.focus ?? ''} onChange={(v) => set('focus', v)} />
        ) : (
          <input aria-labelledby="fo-l" className="in" value={form.focus ?? ''} onChange={(e) => set('focus', e.target.value)} placeholder="What the session is about" />
        )}
        <span className="hint">Blends a focus rank with the query rank; domain and graph signals rank inside this blend.</span>
      </div>
      <Range id="fw" label="Session focus weight" value={form.session_focus_weight} onChange={(v) => set('session_focus_weight', v)} disabled={!focused} />
      <label className="swrow">
        <span>Cross-encoder rerank</span>
        <input type="checkbox" checked={form.rerank} onChange={(e) => set('rerank', e.target.checked)} />
      </label>
      {health && health.rerank !== 'on' && (
        <span className="hint" style={{ marginTop: -12 }}>
          {health.rerank === 'not_configured'
            ? 'No reranker is configured on this deployment: results keep their fused order.'
            : 'The reranker is not answering: results keep their fused order.'}
        </span>
      )}
      <fieldset className="f" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="lbl-t">Signals</legend>
        {TOGGLABLE.map((s) => (
          <label key={s.key} className="swrow" title={s.hint}>
            <span>{s.label}</span>
            <input type="checkbox" aria-label={`Use the ${s.key} signal`} checked={!form.disabled_signals.includes(s.key)} onChange={(e) => toggleSignal(s.key, e.target.checked)} />
          </label>
        ))}
      </fieldset>
      <Range id="db" label="Domain boost" value={form.domain_boost_weight} onChange={(v) => set('domain_boost_weight', v)} disabled={!focused || !form.domains?.length} hint="With a session focus, as the domain signal weight." />
      <div className="f">
        <label htmlFor="gd">Graph depth · {form.graph_depth}</label>
        <input id="gd" type="range" min={0} max={3} value={form.graph_depth} onChange={(e) => set('graph_depth', Number(e.target.value))} />
      </div>
      <Range id="gb" label="Graph boost" value={form.graph_boost_weight} onChange={(v) => set('graph_boost_weight', v)} disabled={!focused || !form.graph_depth} />
      <div className="f">
        <label htmlFor="gr">Graph relationship types</label>
        <ListInput id="gr" value={form.graph_relationship_types} onChange={(v) => set('graph_relationship_types', v)} placeholder="All types" />
      </div>
      <div className="f">
        <label htmlFor="ru">Retrieval unit</label>
        <select id="ru" className="in" value={form.retrieval_unit ?? ''} onChange={(e) => set('retrieval_unit', (e.target.value || undefined) as SearchForm['retrieval_unit'])}>
          <option value="">Default</option>
          <option value="facts">facts</option>
          <option value="chunks">chunks</option>
          <option value="parents">parents</option>
          <option value="auto">auto</option>
        </select>
      </div>

      <h2 data-h="3">Response</h2>
      <div className="f">
        <label>Response mode</label>
        <Seg
          label="Response mode"
          value={form.mode}
          onChange={(v) => set('mode', v)}
          options={[
            { value: 'full', label: 'full' },
            { value: 'index', label: 'index' },
            { value: 'full_only', label: 'full_only' },
          ]}
        />
        <span className="hint">
          {form.mode === 'index' ? 'Every result as a stub.' : form.mode === 'full_only' ? 'Every result in full; no token budget.' : 'Full results until the token budget, then stubs.'}
        </span>
      </div>
      <div className="f">
        <label htmlFor="mr">Max results per page</label>
        <input id="mr" className="in" type="number" min={1} max={SEARCH_MAX_RESULTS} value={form.max_results} onChange={(e) => set('max_results', Math.min(SEARCH_MAX_RESULTS, Math.max(1, Number(e.target.value) || 10)))} />
      </div>
      <div className="f">
        <label htmlFor="tk">Max response tokens</label>
        <input
          id="tk"
          className="in"
          type="number"
          min={0}
          max={200000}
          disabled={form.mode === 'full_only'}
          value={form.max_response_tokens}
          onChange={(e) => set('max_response_tokens', Math.max(0, Number(e.target.value) || 0))}
        />
        <span className="hint">0 turns the budget off. Past the budget, full results are delivered as stubs, never dropped.</span>
      </div>
      <label className="swrow">
        <span>Include branches</span>
        <input type="checkbox" checked={form.include_branches} onChange={(e) => set('include_branches', e.target.checked)} />
      </label>
      <button type="submit" className="btn bp" style={{ justifyContent: 'center' }} disabled={running || standby || !form.query.trim()}>
        {running ? 'Running…' : 'Run search'}
      </button>
      {standby && <span className="hint">Searching starts once the tenant has its first memory.</span>}
    </form>
  );
};
