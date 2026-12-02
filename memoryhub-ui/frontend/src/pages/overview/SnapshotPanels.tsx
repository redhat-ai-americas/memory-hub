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

const Health: React.FC<{ mcpHealthy: boolean }> = ({ mcpHealthy }) => {
  const { data, error, reload } = useApi(() => overviewApi.searchHealth(), []);
  const status = (configured: boolean, available: boolean) => !configured ? 'Not configured' : available ? 'Healthy' : 'Unavailable';
  return <section className="card" aria-label="Component health">
    <div className="ch"><h2 data-h="3">Component health</h2><a className="sm" href={buildHash('/quality')}>Retrieval operations</a></div>
    <dl><dt>Dashboard database</dt><dd>Healthy</dd><dt>MCP</dt><dd>{mcpHealthy ? 'Healthy' : 'Unavailable'}</dd></dl>
    {error ? <ErrorState error={error} onRetry={reload} /> : data ? <dl>
      <dt>Embedding</dt><dd>{status(data.embedding.configured, data.embedding.available)}</dd>
      <dt>Reranker</dt><dd>{status(data.reranker.configured, data.reranker.available)}</dd>
      <dt>Retrieval</dt><dd>{data.retrieval === 'vector' ? 'Vector' : 'Text fallback'}</dd>
    </dl> : <p className="sm muted">Checking search components…</p>}
  </section>;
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
const SnapshotPanels: React.FC<{ mcpHealthy: boolean; refreshEpoch: number }> = ({ mcpHealthy, refreshEpoch }) => {
  const { role, reviewCount } = useApp();
  const [days, setDays] = useState<Days>(7);
  const { data, error, loading, reload } = useApi(() => overviewApi.snapshot(days), [days, refreshEpoch], 60000);
  const user = role === 'user';
  const usage = data?.agent_usage;
  return <>
    <div className="grid-kpi">
      <div className="card"><div className="sm muted kpi-label">New visible memories · 7 days</div><div className="kpi">{data ? fmtInt(data.memories.new_7d) : '—'}</div><div className="sm muted">Previous 7 days: {fmtInt(data?.memories.previous_7d)}</div></div>
      <div className="card"><div className="sm muted kpi-label">{user ? 'Your agents’ searches · 24 hours' : 'Service searches · 24 hours'}</div><div className="kpi">{data ? fmtInt(data.searches.last_24h) : '—'}</div><div className="sm muted">{user ? 'Your own activity only' : 'Unbound services and your actions only'}</div></div>
      {user && <div className="card"><div className="sm muted kpi-label">Agent use of your memories</div><div className="kpi">{usage?.use_rate == null ? '—' : `${Math.round(usage.use_rate * 100)}%`}</div><div className="sm muted">{usage ? `${fmtInt(usage.used)} used · ${fmtInt(usage.skipped)} skipped` : 'No measured use yet'}</div></div>}
      {!user && <div className="card"><div className="sm muted kpi-label">Open contradiction reviews</div><div className="kpi">{fmtInt(reviewCount)}</div><a className="sm" href={buildHash('/review')}>Open review queue</a></div>}
    </div>
    <div className="grid-2-1">
      <section className="card span-2" aria-label="Operation trends">
        <div className="ch"><h2 data-h="3">Memory operations</h2><div className="seg" role="group" aria-label="Activity range">{([1, 7, 30] as const).map((value) => <button key={value} className={days === value ? 'on' : ''} aria-pressed={days === value} onClick={() => setDays(value)}>{value}d</button>)}</div></div>
        {error ? <ErrorState error={error} onRetry={reload} /> : loading && !data ? <p>Loading activity…</p> : data?.activity.length ? <ActivityChart data={data.activity.map((point) => ({ ...point, date: `${point.date}T00:00:00Z` }))} bucketSeconds={86400} range={days === 1 ? '1d' : days === 7 ? '7d' : '30d'} height={220} /> : <p className="sm muted">No visible writes or searches in this period.</p>}
      </section>
      <section className="card" aria-label="Memory categories"><h2 data-h="3">Memory categories</h2>
        {data?.categories.length ? <ul>{data.categories.map((item) => <li key={item.name}><a href={buildHash('/memories', { domain: item.name })}>{item.name}</a> · {fmtInt(item.memory_count)}</li>)}</ul> : <p className="sm muted">No categories in visible memories.</p>}
      </section>
    </div>
    <div className="grid-2-1">{user ? data && <GettingStarted memories={data.memories.current} searches={data.searches.last_24h} used={usage?.used ?? 0} /> : <Health mcpHealthy={mcpHealthy} />}</div>
  </>;
};

export default SnapshotPanels;
