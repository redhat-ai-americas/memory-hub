import React, { useState } from 'react';
import { contradictionsApi } from '@/api/contradictions';
import { overviewApi } from '@/api/overview';
import { preferencesApi } from '@/api/preferences';
import { ACTIVITY_RANGES, ActivityChart } from '@/components/charts';
import { PageHeader, useApp } from '@/components/Shell';
import { ErrorState, Icon, ScopeLabel, SkLines, Standby, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash } from '@/hooks/useHashRoute';
import type { OverviewRange } from '@/types';
import { errorMessage, fmtInt, fmtRelative, scopeMeta, truncate } from '@/utils/format';
import { memoryHref, WriteMemoryModal } from '../common';

const Tile: React.FC<{ label: string; value: string; detail: string; href: string }> = ({ label, value, detail, href }) => (
  <a className="card kpi-card" href={href}>
    <div className="sm muted kpi-label">{label}</div>
    <div className="kpi">{value}</div>
    <div className="sm muted">{detail}</div>
  </a>
);

const GettingStarted: React.FC<{ memories: number; searches: number; used: number }> = ({ memories, searches, used }) => {
  const toast = useToast();
  const { data, error, reload, setData } = useApi(() => preferencesApi.myPrefs(), []);
  if (error) return <section className="card"><ErrorState error={error} onRetry={reload} /></section>;
  if (!data || data.prefs.onboarding?.dismissed) return null;
  const steps = [
    { label: 'Write a memory', done: memories > 0, href: buildHash('/memories') },
    { label: 'Run a search', done: searches > 0, href: buildHash('/search') },
    { label: 'Use a memory through an agent', done: used > 0, href: buildHash('/identities') },
  ];
  const done = steps.filter((step) => step.done).length;
  if (done === steps.length) return null;
  return <section className="card" aria-label="Getting started">
    <div className="ch">
      <div><h2 data-h="3">Getting started</h2><p className="sm muted">{done} of {steps.length} done. Each step takes a minute.</p></div>
      <button type="button" className="btn bl sm" onClick={async () => {
        try { setData(await preferencesApi.saveMyPrefs({ onboarding: { dismissed: true } })); }
        catch (cause) { toast(errorMessage(cause), 'err'); }
      }}>Hide</button>
    </div>
    <div className="bar thin"><span style={{ width: `${Math.round(done / steps.length * 100)}%` }} /></div>
    <div className="onb">{steps.map((step) => <a key={step.label} href={step.href} className={step.done ? 'done' : ''}>
      <span className="chk" aria-hidden="true">{step.done ? '✓' : ''}</span>
      <span><b className="sm">{step.label}</b></span>
    </a>)}</div>
  </section>;
};

/** A person's overview uses one Core aggregate, with optional detail from its owning services. */
const PersonOverview: React.FC = () => {
  const { tenant, refreshCounts } = useApp();
  const [period, setPeriod] = useState<OverviewRange>('7d');
  const [epoch, setEpoch] = useState(0);
  const [writing, setWriting] = useState(false);
  const snapshot = useApi(() => overviewApi.tenantSnapshot(period), [period, epoch], 60000);
  const contradictions = useApi(() => contradictionsApi.contradictionStats(), [epoch], 60000);
  const requests = useApi(() => overviewApi.myRequestCounts(), [epoch], 60000);
  const context = useApi(() => overviewApi.contextAssembly(), [epoch], 60000);
  const data = snapshot.data;
  const scopes = [...(data?.scopes ?? [])].sort((a, b) => b.count - a.count);
  const categories = data?.categories ?? [];
  const usage = data?.agent_usage;
  const refresh = () => { setEpoch((n) => n + 1); refreshCounts(); };

  return <>
    <PageHeader title="Overview" crumbs={[{ label: 'Overview' }]}
      description={<>Health and activity of the memories you can read in tenant <b>{tenant || '…'}</b>. Every number links to your visible records.</>}
      actions={<>
        <button type="button" className="btn bs" onClick={refresh}>Refresh</button>
        <a className="btn bs" href={buildHash('/identities')}>Connect an agent</a>
        <button type="button" className="btn bp" onClick={() => setWriting(true)}><Icon.Plus /> Write memory</button>
      </>}
    />
    <div className="body">
      {snapshot.error && !data ? <section className="card"><ErrorState error={snapshot.error} onRetry={snapshot.reload} /></section> : <>
        <GettingStarted memories={data?.memories.current ?? 0} searches={data?.searches.last_24h ?? 0} used={usage?.used ?? 0} />
        <div className="grid-kpi">
          <Tile label="Current memories" value={data ? fmtInt(data.memories.current) : '—'}
            detail={data ? `${fmtInt(data.memories.new_7d)} written in the last 7 days` : 'Visible current versions'} href={buildHash('/memories')} />
          <Tile label="My agents" value={data?.my_agents == null ? '—' : fmtInt(data.my_agents)}
            detail="Agents linked to you" href={buildHash('/identities')} />
          <Tile label="Searches · 24 h" value={data ? fmtInt(data.searches.last_24h) : '—'}
            detail="Your activity and your agents' activity" href={buildHash('/audit', { op: 'memory.search' })} />
          <Tile label="Open contradictions" value={contradictions.data ? fmtInt(contradictions.data.unresolved) : '—'}
            detail="On memories you can read" href={buildHash('/memories', { flag: 'contradicted' })} />
        </div>
        <div className="tenant-overview-grid">
          <div style={{ display: 'grid', gap: 16, minWidth: 0 }}>
            <section className="card ops" aria-label="Operation trends">
              <div className="ops-head"><div><h2 data-h="3">Memory operations</h2>
                <div className="ops-sub">{ACTIVITY_RANGES.find((range) => range.value === period)?.title}</div></div>
                <div className="ops-tools"><div className="ops-range" role="group" aria-label="Memory operation range">
                  {ACTIVITY_RANGES.map((range) => <button key={range.value} type="button" className={period === range.value ? 'on' : ''}
                    aria-pressed={period === range.value} onClick={() => setPeriod(range.value)}>{range.label}</button>)}
                </div><button type="button" className="ops-refresh" onClick={snapshot.reload} aria-label="Refresh memory operations"><Icon.Refresh size={15} /></button></div>
              </div>
              {data?.activity_period !== period ? <p className="sm muted">Loading activity…</p> : data.activity.length ?
                <ActivityChart data={data.activity} bucketSeconds={data.activity_bucket_seconds} range={period} height={240} /> :
                <Standby>No writes or searches in this period.</Standby>}
              {data && <div className="sm muted" style={{ marginTop: 10 }}>Only your own and your agents' activity is counted.</div>}
            </section>
            <section className="card" aria-label="Recent activity">
              <div className="ch"><h2 data-h="3">Recent activity</h2><a className="sm" href={buildHash('/audit')}>My activity</a></div>
              {!data ? <SkLines lines={4} /> : data.recent.length ? <div className="scroll"><table className="tbl mid">
                <thead><tr><th>When</th><th>Actor</th><th>Operation</th><th>Memory</th><th>Scope</th><th>Decision</th></tr></thead>
                <tbody>{data.recent.map((event) => <tr key={event.id}>
                  <td className="muted">{fmtRelative(event.timestamp)}</td><td>{event.actor_id}</td>
                  <td>{event.event_type.replace(/^memory\./, '')}</td>
                  <td>{event.memory_id ? <a href={memoryHref(event.memory_id)} title={event.memory_stub ?? undefined}>
                    {event.memory_stub ? truncate(event.memory_stub, 56) : `${event.memory_id.slice(0, 8)}…`}
                  </a> : '—'}</td>
                  <td><ScopeLabel scope={event.scope} /></td><td>{event.decision}</td>
                </tr>)}</tbody>
              </table></div> : <Standby>No recent activity.</Standby>}
            </section>
            <section className="card" aria-label="Agent usage">
              <div className="ch"><h2 data-h="3">Do agents use what they get?</h2><span className="sm muted">Last 30 days</span></div>
              <div className="statv">{usage?.use_rate == null ? '—' : `${Math.round(usage.use_rate * 100)}%`}</div>
              <p className="sm muted">{usage ? `${fmtInt(usage.used)} used · ${fmtInt(usage.skipped)} skipped · ${fmtInt(usage.full)} delivered in full` : 'No measured use yet.'}</p>
            </section>
          </div>
          <div style={{ display: 'grid', gap: 16, minWidth: 0 }}>
            <section className="card" aria-label="My memories by scope">
              <div className="ch"><h2 data-h="3">My memories by scope</h2><a className="sm" href={buildHash('/memories')}>View all</a></div>
              {!data ? <SkLines lines={5} /> : scopes.length ? scopes.map((row) => {
                const pct = data.memories.current ? Math.round(row.count / data.memories.current * 100) : 0;
                return <a key={row.scope} className="link-plain" href={buildHash('/memories', { scope: row.scope })}
                  style={{ color: 'inherit', display: 'block', marginTop: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}><ScopeLabel scope={row.scope} /><b>{fmtInt(row.count)}</b></div>
                  <div className="bar"><span style={{ width: `${pct}%`, background: scopeMeta(row.scope).color }} /></div>
                </a>;
              }) : <Standby>Your visible memories are counted here.</Standby>}
            </section>
            <section className="card" aria-label="Memory categories">
              <h2 data-h="3">Memory categories</h2>
              {!data ? <SkLines lines={2} /> : categories.length ? <div className="chips">{categories.map((item) =>
                <a key={item.name} className="tag link-plain" href={buildHash('/memories', { domain: item.name })}>{item.name} {fmtInt(item.memory_count)}</a>)}</div> :
                <p className="sm muted">No categories yet. Add domain tags to memories.</p>}
            </section>
            <section className="card" aria-label="Contradictions">
              <div className="ch"><h2 data-h="3">Contradictions</h2><span className="lbl blue">Readable records only</span></div>
              <p className="sm">{contradictions.data ? `${fmtInt(contradictions.data.unresolved)} open on memories you can read.` : 'Loading reports…'}</p>
              <a className="sm" href={buildHash('/memories', { flag: 'contradicted' })}>Show those memories</a>
            </section>
            <section className="card" aria-label="My open requests">
              <div className="ch"><h2 data-h="3">My open requests</h2><a className="sm" href={buildHash('/review')}>My requests</a></div>
              <p className="sm">{requests.error ? 'Requests could not be loaded.' : requests.data ? `${fmtInt(requests.data.counts.open)} waiting for a decision` : 'Loading requests…'}</p>
            </section>
            <section className="card" aria-label="Context assembly">
              <h2 data-h="3">Context assembly</h2>
              {context.error ? <ErrorState error={context.error} onRetry={context.reload} compact /> :
                <p className="sm">{context.data?.runs ? `${fmtInt(Math.round(context.data.avg.tokens))} average tokens per search · ${fmtInt(context.data.runs)} measured runs` : context.data ? 'No measured searches yet.' : 'Loading…'}</p>}
            </section>
          </div>
        </div>
      </>}
    </div>
    {writing && <WriteMemoryModal onClose={() => setWriting(false)} onSaved={refresh} />}
  </>;
};

export default PersonOverview;
