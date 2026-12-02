import React, { useState } from 'react';
import { overviewApi } from '@/api/overview';
import { preferencesApi } from '@/api/preferences';
import { ActivityChart } from '@/components/charts';
import { useApp } from '@/components/Shell';
import { ErrorState, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash } from '@/hooks/useHashRoute';
import { errorMessage, fmtInt } from '@/utils/format';

type Days = 1 | 7 | 30;

const Health: React.FC<{ refreshEpoch: number }> = ({ refreshEpoch }) => {
  const { data, error, reload } = useApi(() => overviewApi.componentHealth(), [refreshEpoch], 30000);
  const status = { healthy: 'Healthy', degraded: 'Degraded', down: 'Unavailable', not_configured: 'Not configured', idle: 'Idle' };
  return <section className="card" aria-label="Component health">
    <div className="ch"><h2 data-h="3">Component health</h2><a className="sm" href={buildHash('/quality')}>Retrieval operations</a></div>
    {error ? <ErrorState error={error} onRetry={reload} /> : data ? <dl>{data.items.map((item) =>
      <React.Fragment key={item.key}><dt>{item.name}</dt><dd title={item.detail ?? undefined}>{status[item.status]}</dd></React.Fragment>,
    )}</dl> : <p className="sm muted">Checking components…</p>}
  </section>;
};

const MyRequests: React.FC<{ refreshEpoch: number }> = ({ refreshEpoch }) => {
  const state = useApi(() => overviewApi.myRequestCounts(), [refreshEpoch]);
  return <div className="card" aria-label="My open requests">
    <div className="sm muted kpi-label">My open requests</div>
    {state.error ? <ErrorState error={state.error} onRetry={state.reload} compact /> : <div className="kpi">{fmtInt(state.data?.counts.open)}</div>}
    <a className="sm" href={buildHash('/review')}>View my requests</a>
  </div>;
};

const AdminGovernance: React.FC<{ refreshEpoch: number }> = ({ refreshEpoch }) => {
  const reviews = useApi(() => overviewApi.reviewCounts(), [refreshEpoch]);
  const quota = useApi(() => overviewApi.quotaUsage(), [refreshEpoch]);
  const context = useApi(() => overviewApi.contextAssembly(), [refreshEpoch]);
  const counts = reviews.data?.counts;
  const total = counts ? Object.values(counts).reduce((sum, count) => sum + count, 0) : null;
  return <div className="grid-2-1">
    <section className="card" aria-label="Pending approvals">
      <div className="ch"><h2 data-h="3">Pending approvals</h2><a className="sm" href={buildHash('/review')}>Review queue</a></div>
      {reviews.error ? <ErrorState error={reviews.error} onRetry={reviews.reload} compact /> : <>
        <div className="kpi">{fmtInt(total)}</div>
        {counts && <p className="sm muted">{Object.entries(counts).filter(([, count]) => count > 0).map(([kind, count]) => `${kind.replace(/_/g, ' ')} ${count}`).join(' · ') || 'No approvals waiting'}</p>}
        {Boolean(counts?.enterprise) && <div className="alert" role="status">Enterprise approval needs review</div>}
      </>}
    </section>
    <section className="card" aria-label="Governance usage">
      <div className="ch"><h2 data-h="3">Governance &amp; context</h2><a className="sm" href={buildHash('/settings')}>Tenant settings</a></div>
      {quota.error ? <ErrorState error={quota.error} onRetry={quota.reload} compact /> : <p className="sm">Tenant quota: {quota.data ? `${fmtInt(quota.data.used)} / ${quota.data.limit == null ? 'No limit' : fmtInt(quota.data.limit)}` : '…'}</p>}
      {context.error ? <ErrorState error={context.error} onRetry={context.reload} compact /> : <p className="sm">Context assembled: {context.data?.runs ? `${fmtInt(Math.round(context.data.avg.tokens))} tokens per search, ${fmtInt(context.data.runs)} visible samples` : context.data ? 'No visible search samples' : '…'}</p>}
    </section>
  </div>;
};

const GettingStarted: React.FC<{ memories: number; searches: number; used: number }> = ({ memories, searches, used }) => {
  const toast = useToast();
  const { data, error, reload, setData } = useApi(() => preferencesApi.myPrefs(), []);
  if (error) return <section className="card"><ErrorState error={error} onRetry={reload} /></section>;
  if (!data || data.prefs.onboarding.dismissed) return null;
  const steps = [
    { label: 'Write a memory', done: memories > 0, href: buildHash('/memories') },
    { label: 'Run a search', done: searches > 0, href: buildHash('/search') },
    { label: 'Use a memory through an agent', done: used > 0, href: buildHash('/identities') },
  ];
  if (steps.every((step) => step.done)) return null;
  return <section className="card" aria-label="Getting started">
    <div className="ch"><h2 data-h="3">Getting started</h2><button className="link-btn" onClick={async () => {
      try { setData(await preferencesApi.saveMyPrefs({ onboarding: { dismissed: true } })); }
      catch (cause) { toast(errorMessage(cause), 'err'); }
    }}>Dismiss</button></div>
    <ol>{steps.map((step) => <li key={step.label}>{step.done ? '✓ ' : ''}<a href={step.href}>{step.label}</a></li>)}</ol>
  </section>;
};

/** Shared Core overview aggregates, projected differently for people and admins. */
const SnapshotPanels: React.FC<{ refreshEpoch: number }> = ({ refreshEpoch }) => {
  const { role } = useApp();
  const [days, setDays] = useState<Days>(7);
  const { data, error, loading, reload } = useApi(() => overviewApi.snapshot(days), [days, refreshEpoch], 60000);
  const user = role === 'user';
  const usage = data?.agent_usage;
  return <>
    <div className="grid-kpi">
      <div className="card"><div className="sm muted kpi-label">New visible memories · 7 days</div><div className="kpi">{data ? fmtInt(data.memories.new_7d) : '—'}</div><div className="sm muted">Previous 7 days: {fmtInt(data?.memories.previous_7d)}</div></div>
      <div className="card"><div className="sm muted kpi-label">{user ? 'Your agents’ searches · 24 hours' : 'Service searches · 24 hours'}</div><div className="kpi">{data ? fmtInt(data.searches.last_24h) : '—'}</div><div className="sm muted">{user ? 'Your own activity only' : 'Unbound services and your actions only'}</div></div>
      {user && <div className="card"><div className="sm muted kpi-label">Agent use of your memories</div><div className="kpi">{usage?.use_rate == null ? '—' : `${Math.round(usage.use_rate * 100)}%`}</div><div className="sm muted">{usage ? `${fmtInt(usage.used)} used · ${fmtInt(usage.skipped)} skipped` : 'No measured use yet'}</div></div>}
      {user && <MyRequests refreshEpoch={refreshEpoch} />}
    </div>
    <div className="grid-2-1">
      <section className="card span-2" aria-label="Operation trends">
        <div className="ch"><h2 data-h="3">Memory operations</h2><div className="seg" role="group" aria-label="Activity range">{([1, 7, 30] as const).map((value) => <button key={value} className={days === value ? 'on' : ''} aria-pressed={days === value} onClick={() => setDays(value)}>{value}d</button>)}</div></div>
        {error ? <ErrorState error={error} onRetry={reload} /> : loading && !data ? <p>Loading activity…</p> : data?.activity.length ? <ActivityChart data={data.activity.map((point) => ({ ...point, date: point.date.includes('T') ? point.date : `${point.date}T00:00:00Z` }))} bucketSeconds={data.activity_bucket_seconds ?? 86400} range={days === 1 ? '1d' : days === 7 ? '7d' : '30d'} height={220} /> : <p className="sm muted">No visible writes or searches in this period.</p>}
      </section>
      <section className="card" aria-label="Memory categories"><h2 data-h="3">Memory categories</h2>
        {data?.categories.length ? <ul>{data.categories.map((item) => <li key={item.name}><a href={buildHash('/memories', { domain: item.name })}>{item.name}</a> · {fmtInt(item.memory_count)}</li>)}</ul> : <p className="sm muted">No categories in visible memories.</p>}
      </section>
    </div>
    <div className="grid-2-1">{user ? data && <GettingStarted memories={data.memories.current} searches={data.searches.last_24h} used={usage?.used ?? 0} /> : <Health refreshEpoch={refreshEpoch} />}</div>
    {!user && <AdminGovernance refreshEpoch={refreshEpoch} />}
  </>;
};

export default SnapshotPanels;
