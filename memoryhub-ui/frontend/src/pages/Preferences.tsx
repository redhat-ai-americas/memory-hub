import React, { useEffect, useState } from 'react';
import { preferencesApi } from '@/api/preferences';
import { PageHeader, ROLE_LABEL, useApp } from '@/components/Shell';
import { ErrorState, SkLines, Switch, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash } from '@/hooks/useHashRoute';
import type { BehaviorBody, BehaviorChoice, BehaviorProfile, MyPrefs, MyPrefsResponse, PrefsPatch } from '@/types';
import type { PromotionSharing } from '@/types/preferences';
import { errorMessage, fmtInt } from '@/utils/format';

/**
 * Preferences & privacy (#723): the person's defaults for new memories, what
 * their agents may remember, Dreaming, and their data. The same preferences
 * reach their agents: MCP write_memory uses the default weight and refuses what
 * the person asked never to store (`profile.enforced`), and Dreaming skips a
 * person who turned it off.
 */
/** GET /api/me source: how the person signed in. */
const SIGN_IN_LABEL: Record<string, string> = { 'oauth-proxy': 'OpenShift sign-in', open: 'Open mode', password: 'Password', api_key: 'API key' };

const Preferences: React.FC = () => {
  const toast = useToast();
  const { me } = useApp();
  const { data, error, loading, reload, setData } = useApi<MyPrefsResponse>(() => preferencesApi.myPrefs(), []);
  const sharing = useApi<PromotionSharing>(() => preferencesApi.promotionSharing(), []);
  const [p, setP] = useState<MyPrefs | null>(null);
  const [busy, setBusy] = useState(false);
  const [sharingBusy, setSharingBusy] = useState(false);
  const [memoryId, setMemoryId] = useState('');
  const [recipient, setRecipient] = useState('');
  useEffect(() => {
    if (data) setP(structuredClone(data.prefs));
  }, [data]);

  const change = data && p ? patchFor(data.prefs, p) : null;
  const save = async () => {
    if (!change) return;
    setBusy(true);
    try {
      setData(await preferencesApi.saveMyPrefs(change));
      toast('Preferences saved.');
    } catch (e) {
      toast(errorMessage(e), 'err');
    } finally {
      setBusy(false);
    }
  };

  const setSharing = async (enabled: boolean) => {
    setSharingBusy(true);
    try {
      await preferencesApi.setPromotionSharing(enabled);
      sharing.reload();
      toast(enabled ? 'Promotion invitations enabled.' : 'Promotion invitations disabled.');
    } catch (e) {
      toast(errorMessage(e), 'err');
    } finally {
      setSharingBusy(false);
    }
  };
  const invite = async () => {
    setSharingBusy(true);
    try {
      await preferencesApi.inviteToPropose(memoryId.trim(), recipient.trim());
      setMemoryId('');
      setRecipient('');
      sharing.reload();
      toast('Invitation sent. Only this person can propose publishing this memory.');
    } catch (e) {
      toast(errorMessage(e), 'err');
    } finally {
      setSharingBusy(false);
    }
  };
  const revokeInvitation = async (id: string) => {
    setSharingBusy(true);
    try {
      await preferencesApi.revokePromotionInvitation(id);
      sharing.reload();
      toast('Invitation revoked.');
    } catch (e) {
      toast(errorMessage(e), 'err');
    } finally {
      setSharingBusy(false);
    }
  };

  const a = data?.account;
  return (
    <>
      <PageHeader
        title="Preferences & privacy"
        description="Your defaults for new memories, what your agents may remember, and your data. Platform admins never read your personal memories."
        actions={
          <>
            {change && (
              <button type="button" className="btn bg" disabled={busy} onClick={() => data && setP(structuredClone(data.prefs))}>
                Discard
              </button>
            )}
            <button type="button" className="btn bp" disabled={!change || busy} onClick={save}>
              {busy ? 'Saving…' : 'Save changes'}
            </button>
          </>
        }
      />
      <div className="body">
        {error && !data ? (
          <ErrorState error={error} onRetry={reload} />
        ) : loading && !data ? (
          <div className="card">
            <SkLines lines={10} />
          </div>
        ) : (
          p &&
          a &&
          data && (
            <div className="row-wrap">
              <div className="col-main">
                {!data.saved && (
                  <div className="alert" role="status">
                    <span className="sm">You have not saved preferences yet, so your tenant&apos;s defaults apply. Saving keeps your choices when those defaults change.</span>
                  </div>
                )}
                <section className="card" aria-labelledby="wr-h">
                  <h2 data-h="3" id="wr-h">
                    Writing memories
                  </h2>
                  <p className="sm muted" style={{ margin: '6px 0 14px' }}>
                    The default scope is used when you write a memory in the dashboard. The default weight is also used when your agents write without one.
                  </p>
                  <div className="fg" style={{ marginTop: 0 }}>
                    <div className="f">
                      <label htmlFor="ds">Default scope</label>
                      <select
                        id="ds"
                        className="in"
                        value={p.write.default_scope}
                        onChange={(e) => setP({ ...p, write: { ...p.write, default_scope: e.target.value as MyPrefs['write']['default_scope'] } })}
                      >
                        <option value="user">User — only you</option>
                        <option value="project">Project</option>
                        <option value="campaign">Campaign</option>
                        <option value="role">Role</option>
                      </select>
                    </div>
                    <div className="f">
                      <label htmlFor="dw">Default weight · {p.write.default_weight.toFixed(2)}</label>
                      <input
                        id="dw"
                        type="range"
                        min={0}
                        max={100}
                        value={Math.round(p.write.default_weight * 100)}
                        onChange={(e) => setP({ ...p, write: { ...p.write, default_weight: Number(e.target.value) / 100 } })}
                      />
                      <span className="hint">At 0.80 or more, agents get the full text instead of a stub.</span>
                    </div>
                  </div>
                </section>

                <section className="card" aria-labelledby="pv-h">
                  <h2 data-h="3" id="pv-h">
                    Privacy
                  </h2>
                  <div className="row">
                    <span><b className="sm">Let others propose promoting my memories</b>
                      <span className="hint" style={{ display: 'block' }}>Invite a named person to propose publishing one personal memory to a project. A Platform Admin decides the request. Your other memories stay private.</span></span>
                    <Switch on={sharing.data?.enabled ?? false} disabled={sharingBusy || !sharing.data}
                      onChange={setSharing} label="Let others propose promoting my memories" />
                  </div>
                  {sharing.error && <ErrorState error={sharing.error} onRetry={sharing.reload} />}
                  {sharing.data?.enabled && <div className="form-stack" style={{ marginTop: 16 }}>
                    <div className="fg">
                      <div className="f"><label htmlFor="invite-memory">Personal memory ID</label>
                        <input id="invite-memory" className="in mono" value={memoryId} onChange={e => setMemoryId(e.target.value)}
                          placeholder="Copy from Memory detail" /></div>
                      <div className="f"><label htmlFor="invite-person">Person's sign-in name</label>
                        <input id="invite-person" className="in" value={recipient} onChange={e => setRecipient(e.target.value)} /></div>
                    </div>
                    <button type="button" className="btn bs" disabled={sharingBusy || !memoryId.trim() || !recipient.trim()} onClick={invite}>Send invitation</button>
                    <p className="hint">Find a memory in <a href={buildHash('/memories', { scope: 'user' })}>Memory browser</a> and copy its ID from the detail page.</p>
                    {sharing.data.invitations.length > 0 && <div><b className="sm">Active invitations</b>
                      {sharing.data.invitations.map(invitation => <div className="row" key={invitation.id}>
                        <span className="sm">{invitation.memory_stub} · {invitation.recipient}</span>
                        <button type="button" className="btn bg" disabled={sharingBusy} onClick={() => revokeInvitation(invitation.id)}>Revoke</button>
                      </div>)}
                    </div>}
                  </div>}
                  <div className="row">
                    <span><b className="sm">Show me in team pickers</b>
                      <span className="hint" style={{ display: 'block' }}>This control becomes available when project and team directories enforce a person's choice.</span></span>
                    <Switch on={false} disabled label="Show me in team pickers" />
                  </div>
                  <div className="row">
                    <span>
                      <b className="sm">Admin access to my personal memories</b>
                      <span className="hint" style={{ display: 'block' }}>
                        Platform admins cannot inspect your personal memories or your individual activity. Any authorized incident access is recorded and appears in your read history.
                      </span>
                    </span>
                    <span className="lbl g">Always off</span>
                  </div>
                </section>

                <BehaviorSection p={p} setP={setP} profile={data.profile} saved={data.prefs.behavior} history={data.behavior_history} />

                <section className="card" aria-labelledby="dr-h">
                  <h2 data-h="3" id="dr-h">
                    Dreaming
                  </h2>
                  <div className="row">
                    <span>
                      <b className="sm">Turn my agents&apos; conversations into memories</b>
                      <span className="hint" style={{ display: 'block' }}>
                        When off, Dreaming extracts nothing from conversations your agents take part in, whoever starts the run.
                      </span>
                    </span>
                    <Switch on={p.dreaming.enabled} onChange={(on) => setP({ ...p, dreaming: { ...p.dreaming, enabled: on } })} label="Turn my agents' conversations into memories" />
                  </div>
                  {me?.labs && <div className="f" style={{ marginTop: 14 }}>
                    <label htmlFor="fade-days">Suggest fading a memory after</label>
                    <span style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
                      <input id="fade-days" className="in auto" aria-label="Dreaming fade days" type="number" min={14} max={365}
                        value={p.dreaming.fade_after_days}
                        onChange={(e) => setP({ ...p, dreaming: { ...p.dreaming, fade_after_days: Number(e.target.value) } })}
                        style={{ width: 90 }} />
                      <span className="sm">days without use</span>
                    </span>
                    <span className="hint">Applies to your personal memories. Shared memories follow the tenant policy.</span>
                  </div>}
                </section>

                <section className="card" aria-labelledby="yd-h">
                  <h2 data-h="3" id="yd-h">
                    Your data
                  </h2>
                  <p className="sm muted" style={{ margin: '6px 0 14px' }}>
                    {fmtInt(a.own_memories)} personal {a.own_memories === 1 ? 'memory belongs' : 'memories belong'} to you and your agents. The download holds only these,
                    current versions, not project or shared memories you wrote.
                  </p>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <a className="btn bs" href={preferencesApi.exportMineUrl()} download>
                      Download my memories (JSONL)
                    </a>
                    <a className="btn bg" href={buildHash('/memories', { scope: 'user' })}>
                      Browse my memories
                    </a>
                  </div>
                </section>
              </div>

              <aside className="col-side">
                <section className="card" aria-labelledby="ac-h">
                  <h2 data-h="3" id="ac-h">
                    Account
                  </h2>
                  <dl className="dl" style={{ marginTop: 14 }}>
                    <dt>Username</dt>
                    <dd className="mono">{a.username}</dd>
                    {me?.email && (
                      <>
                        <dt>Email</dt>
                        <dd>{me.email}</dd>
                      </>
                    )}
                    <dt>Role</dt>
                    <dd>{ROLE_LABEL[a.role]}</dd>
                    {me?.source && (
                      <>
                        <dt>Signed in via</dt>
                        <dd>{SIGN_IN_LABEL[me.source] ?? me.source}</dd>
                      </>
                    )}
                  </dl>
                </section>
                <section className="card" aria-labelledby="rd-h">
                  <h2 data-h="3" id="rd-h">
                    What you can read
                  </h2>
                  <dl className="dl" style={{ marginTop: 14 }}>
                    <dt>Agents</dt>
                    <dd>{a.agents.length ? a.agents.join(', ') : <a href={buildHash('/identities')}>Link an agent</a>}</dd>
                    <dt>Projects</dt>
                    <dd>{a.projects.length ? a.projects.join(', ') : '—'}</dd>
                    <dt>Roles</dt>
                    <dd>{a.roles.length ? a.roles.join(', ') : '—'}</dd>
                  </dl>
                  <p className="hint" style={{ marginBottom: 0 }}>
                    Plus every organizational and enterprise memory. Teams on <a href={buildHash('/projects', { kind: 'teams' })}>Projects &amp; teams</a> add projects.
                  </p>
                </section>
              </aside>
            </div>
          )
        )}
      </div>
    </>
  );
};

/** The profile without its schema and revision: what PATCH accepts. */
const bodyOf = (b: BehaviorBody | BehaviorProfile): BehaviorBody => ({
  template: b.template,
  include: b.include,
  exclude: b.exclude,
  custom_exclude: b.custom_exclude,
  confirmation: b.confirmation,
  cadence: b.cadence,
  update: b.update,
});

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** The sections that changed, or null when nothing did. */
const patchFor = (saved: MyPrefs, edited: MyPrefs): PrefsPatch | null => {
  const change: PrefsPatch = {};
  if (!same(saved.write, edited.write)) change.write = edited.write;
  if (!same(saved.dreaming, edited.dreaming)) change.dreaming = edited.dreaming;
  if (!same(bodyOf(saved.behavior), bodyOf(edited.behavior))) change.behavior = bodyOf(edited.behavior);
  return Object.keys(change).length ? change : null;
};

const CATEGORY: Record<string, string> = {
  preferences: 'Preferences — how you like things done',
  project_decisions: 'Project decisions and their reasons',
  procedures: 'Procedures and how-tos',
  facts: 'Reusable facts',
};
const EXCLUDE: Record<string, string> = {
  credentials: 'Credentials and secrets',
  personal_data: 'Personal data',
  health: 'Health information',
  customer_data: 'Customer data',
};
const CHOICE: Record<BehaviorChoice, Record<string, string>> = {
  confirmation: { always: 'Always ask me first', sensitive: 'Ask when it may be sensitive', never: 'Never ask' },
  cadence: { every_turn: 'After every turn', session_end: 'At the end of a session', explicit: 'Only when I ask' },
  update: { supersede: 'Replace the old memory', branch: 'Keep both as versions', ask: 'Ask me' },
};
const CHOICE_LABEL: Record<BehaviorChoice, string> = {
  confirmation: 'Confirm before saving',
  cadence: 'When to look for memories',
  update: 'When something changes',
};
const TEMPLATE: Record<string, { title: string; body: string }> = {
  balanced: { title: 'Balanced', body: 'Preferences, decisions, procedures and facts; asks for anything sensitive.' },
  conservative: { title: 'Conservative', body: 'Only preferences and decisions, only when you ask, always confirmed.' },
  proactive: { title: 'Proactive', body: 'Looks after every turn and saves without asking. Credentials are still excluded.' },
};
const TEMPLATE_KEYS = ['include', 'exclude', 'confirmation', 'cadence', 'update'] as const;
const MAX_TOPICS = 20;

/** Memory-behavior profile: versioned; the write path applies `profile.enforced`, the rest records intent. */
const BehaviorSection: React.FC<{
  p: MyPrefs;
  setP: (p: MyPrefs) => void;
  profile: MyPrefsResponse['profile'];
  saved: BehaviorProfile;
  history: BehaviorProfile[];
}> = ({ p, setP, profile, saved, history }) => {
  const b = p.behavior;
  const [custom, setCustom] = useState('');
  const enforced = new Set(profile.enforced);
  // Like the server: a named template whose settings no longer match it is custom.
  const withTemplate = (next: BehaviorProfile): BehaviorProfile => {
    const t = next.template === 'custom' ? undefined : profile.templates[next.template];
    return t && TEMPLATE_KEYS.some((k) => !same(next[k], t[k])) ? { ...next, template: 'custom' } : next;
  };
  const set = (patch: Partial<BehaviorBody>) => setP({ ...p, behavior: withTemplate({ ...b, ...patch }) });
  const applyTemplate = (name: keyof MyPrefsResponse['profile']['templates']) =>
    setP({ ...p, behavior: { ...b, ...bodyOf(profile.templates[name]), custom_exclude: b.custom_exclude, template: name } });
  const toggle = (key: 'include' | 'exclude', value: string, order: string[]) =>
    set({ [key]: order.filter((x) => (x === value ? !b[key].includes(x) : b[key].includes(x))) });
  const addTopic = () => {
    const v = custom.split(/\s+/).filter(Boolean).join(' ');
    if (v && !b.custom_exclude.some((x) => x.toLowerCase() === v.toLowerCase()) && b.custom_exclude.length < MAX_TOPICS) set({ custom_exclude: [...b.custom_exclude, v] });
    setCustom('');
  };
  const previous = history[0];
  const download = () => {
    const blob = new Blob([JSON.stringify({ schema: saved.schema, revision: saved.revision, ...bodyOf(b) }, null, 2)], { type: 'application/json' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = `memoryhub-profile-r${saved.revision}.json`;
    link.click();
    URL.revokeObjectURL(link.href);
  };
  const changed = !same(bodyOf(b), bodyOf(saved));
  return (
    <section className="card" aria-labelledby="mb-h">
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'baseline', flexWrap: 'wrap' }}>
        <h2 data-h="3" id="mb-h">
          What agents remember
        </h2>
        <span className="hint" data-testid="profile-revision">
          Profile revision {saved.revision}
          {saved.updated_at ? ` · ${new Date(saved.updated_at).toLocaleDateString()}` : ' · default'}
          {changed ? ' · unsaved changes' : ''}
        </span>
      </div>
      <div className="alert" style={{ margin: '10px 0 14px' }}>
        <span className="sm">
          MemoryHub refuses your agents&apos; writes that hold what you mark <b>Applied</b> below. Credentials are blocked for everyone by the platform&apos;s curation
          rules. The other choices are saved as <span className="code">{profile.schema}</span> for agent hosts, which apply them as they add support.
        </span>
      </div>
      <div className="tplpick" role="radiogroup" aria-label="Profile">
        {Object.entries(TEMPLATE).map(([id, t]) => (
          <label key={id} className={b.template === id ? 'on' : ''}>
            <input type="radio" name="tpl" checked={b.template === id} onChange={() => applyTemplate(id as keyof MyPrefsResponse['profile']['templates'])} />
            <span>
              <b>{t.title}</b>
              <span className="hint" style={{ display: 'block' }}>
                {t.body}
              </span>
            </span>
          </label>
        ))}
      </div>
      {b.template === 'custom' && <p className="hint">Custom — changed from a template.</p>}

      <h4 style={{ margin: '18px 0 8px', fontSize: 14, fontWeight: 600 }}>Look for</h4>
      <div className="checkgrid">
        {profile.categories.map((c) => (
          <label key={c}>
            <input type="checkbox" checked={b.include.includes(c)} onChange={() => toggle('include', c, profile.categories)} />
            {CATEGORY[c] ?? c}
          </label>
        ))}
      </div>
      <p className="hint">Looking for something does not force saving it.</p>

      <h4 style={{ margin: '18px 0 8px', fontSize: 14, fontWeight: 600 }}>Never store</h4>
      <div className="checkgrid">
        {profile.excludes.map((c) => (
          <label key={c}>
            <input type="checkbox" checked={b.exclude.includes(c)} onChange={() => toggle('exclude', c, profile.excludes)} />
            {EXCLUDE[c] ?? c}
            {enforced.has(c) && <span className="lbl s-org" title="MemoryHub refuses agent writes that match it while it is checked">Applied</span>}
          </label>
        ))}
      </div>
      <h4 style={{ margin: '14px 0 6px', fontSize: 14, fontWeight: 600 }}>
        Topics to never store {enforced.has('custom_exclude') && <span className="lbl s-org">Applied</span>}
      </h4>
      <p className="hint" style={{ marginTop: 0 }}>
        Matched as whole words, in any letter case. Up to {MAX_TOPICS}.
      </p>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }} aria-label="Topics to never store">
        {b.custom_exclude.map((x) => (
          <span key={x} className="chip">
            {x}
            <button type="button" aria-label={`Remove ${x}`} onClick={() => set({ custom_exclude: b.custom_exclude.filter((y) => y !== x) })}>
              ×
            </button>
          </span>
        ))}
      </div>
      <form
        style={{ display: 'flex', gap: 8, marginTop: 8, maxWidth: 420 }}
        onSubmit={(e) => {
          e.preventDefault();
          addTopic();
        }}
      >
        <input
          className="in"
          placeholder="Add a topic, e.g. salary"
          maxLength={200}
          value={custom}
          onChange={(e) => setCustom(e.target.value)}
          aria-label="Add a topic to never store"
          disabled={b.custom_exclude.length >= MAX_TOPICS}
        />
        <button type="submit" className="btn bs" disabled={!custom.trim() || b.custom_exclude.length >= MAX_TOPICS}>
          Add
        </button>
      </form>

      <div className="fg" style={{ marginTop: 18 }}>
        {(Object.keys(CHOICE) as BehaviorChoice[]).map((k) => (
          <div className="f" key={k}>
            <label htmlFor={`mb-${k}`}>{CHOICE_LABEL[k]}</label>
            <select id={`mb-${k}`} className="in" value={b[k]} onChange={(e) => set({ [k]: e.target.value } as Partial<BehaviorBody>)}>
              {profile.choices[k].map((v) => (
                <option key={v} value={v}>
                  {CHOICE[k][v] ?? v}
                </option>
              ))}
            </select>
          </div>
        ))}
      </div>

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 16 }}>
        <button type="button" className="btn bg sm" onClick={download}>
          Download profile (JSON)
        </button>
        {previous && (
          <button type="button" className="btn bg sm" onClick={() => setP({ ...p, behavior: { ...b, ...bodyOf(previous) } })}>
            Revert to revision {previous.revision}
          </button>
        )}
      </div>
    </section>
  );
};

export default Preferences;
