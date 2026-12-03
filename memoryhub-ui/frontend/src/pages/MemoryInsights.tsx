import React, { useState } from 'react';
import { api } from '@/api/client';
import { ErrorState, SkLines } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash } from '@/hooks/useHashRoute';
import type { MemoryAccessLog, MemoryContext, MemorySource, MemoryUsage } from '@/types';
import { fmtDateTime, fmtRelative, truncate } from '@/utils/format';

const Loading: React.FC = () => <div className="card"><SkLines lines={4} /></div>;

const AccessLog: React.FC<{ id: string }> = ({ id }) => {
  const [page, setPage] = useState(1);
  const { data, error, loading, reload } = useApi<MemoryAccessLog>(() => api.memoryAccessLog(id, page), [id, page]);
  if (loading && !data) return <Loading />;
  if ((error as { status?: number } | null)?.status === 403) return <div className="card">Only the author or a project manager may see who accessed this memory.</div>;
  if (error) return <ErrorState error={error} onRetry={reload} />;
  return <section className="card">
    <h2 data-h="3">Access log</h2>
    <p className="hint">Recorded reads and deliveries for this memory and its versions.</p>
    {data?.items.length ? data.items.map((event) => <div className="side-item" key={event.id}>
      <b>{event.operation}</b> · {event.decision}
      <div className="sm muted">{event.actor_id ?? 'Unknown actor'}{event.driver_id && event.driver_id !== event.actor_id ? ` via ${event.driver_id}` : ''} · {fmtDateTime(event.timestamp)}</div>
    </div>) : <p className="muted">No recorded access yet.</p>}
    {data && data.total > data.per_page && <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginTop: 12 }}>
      <button className="btn bs" type="button" disabled={page <= 1} onClick={() => setPage((n) => n - 1)}>Previous</button>
      <span className="sm">Page {page} of {Math.ceil(data.total / data.per_page)}</span>
      <button className="btn bs" type="button" disabled={page * data.per_page >= data.total} onClick={() => setPage((n) => n + 1)}>Next</button>
    </div>}
  </section>;
};

const Usage: React.FC<{ id: string }> = ({ id }) => {
  const [days, setDays] = useState(30);
  const { data, error, loading, reload } = useApi<MemoryUsage>(() => api.memoryUsage(id, days), [id, days]);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorState error={error} onRetry={reload} />;
  return <section className="card">
    <div className="ch"><h2 data-h="3">Usage</h2><label className="sm">Period <select className="in auto" value={days} onChange={(e) => setDays(Number(e.target.value))}>
      <option value={7}>7 days</option><option value={30}>30 days</option><option value={90}>90 days</option>
    </select></label></div>
    <dl className="kv wide">
      <dt>Delivered to agents</dt><dd>{data?.served ?? 0}</dd>
      <dt>Used after delivery</dt><dd>{data?.used ?? 0}</dd>
      <dt>Skipped as a stub</dt><dd>{data?.skipped ?? 0}</dd>
      <dt>Delivered in full</dt><dd>{data?.full ?? 0}</dd>
      <dt>Direct reads</dt><dd>{data?.reads ?? 0}</dd>
      <dt>Last direct read</dt><dd>{data?.last ? fmtRelative(data.last) : 'Never'}</dd>
    </dl>
    <p className="hint">Usage is derived from recorded audit events. A zero means no event was recorded in this period.</p>
  </section>;
};

const Source: React.FC<{ id: string }> = ({ id }) => {
  const { data, error, loading, reload } = useApi<MemorySource>(() => api.memorySource(id), [id]);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorState error={error} onRetry={reload} />;
  return <section className="card">
    <h2 data-h="3">Source</h2>
    <dl className="kv wide">
      <dt>Recorded as</dt><dd>{data?.source ?? 'Unknown'}</dd>
      <dt>Upstream trust</dt><dd>{data?.upstream_trust_level ?? 'Not recorded'}</dd>
      <dt>Written by</dt><dd>{data?.actor_id ?? 'Not available'}</dd>
      <dt>Created</dt><dd>{data?.created_at ? fmtDateTime(data.created_at) : 'Not recorded'}</dd>
      <dt>Document</dt><dd>{data?.document_id ?? 'No document reference recorded'}</dd>
      <dt>Conversation</dt><dd>{data?.conversation_id ?? 'No conversation reference recorded'}</dd>
      <dt>Extraction run</dt><dd>{data?.extraction_run_id ?? 'Not recorded'}</dd>
    </dl>
    <h3 data-h="4">Provenance notes</h3>
    {data?.provenance?.length ? data.provenance.map((branch) => <div className="side-item" key={branch.id}>
      <div style={{ whiteSpace: 'pre-wrap' }}>{branch.content}</div><div className="sm muted">{fmtDateTime(branch.created_at)}</div>
    </div>) : <p className="muted">No provenance note recorded.</p>}
  </section>;
};

export const MemoryInsights: React.FC<{ id: string; tab: string; detail: MemoryContext; admin: boolean }> = ({ id, tab, detail, admin }) => {
  if (tab === 'access') return admin ? <div className="card">Individual access activity is not available to administrators.</div> : <AccessLog id={id} />;
  if (tab === 'usage') return <Usage id={id} />;
  if (tab === 'source') return <Source id={id} />;
  return <section className="card">
    <h2 data-h="3">Similar memories</h2>
    {detail.similar.length ? detail.similar.map((memory) => <div className="side-item" key={memory.id}>
      <a href={buildHash(`/memory/${memory.id}`)}>{truncate(memory.stub, 100)}</a>
      <span className="sm muted"> · score {memory.score.toFixed(2)}</span>
    </div>) : <p className="muted">No similar memory is visible.</p>}
    <p className="hint">Only memories you can read are compared.</p>
  </section>;
};
