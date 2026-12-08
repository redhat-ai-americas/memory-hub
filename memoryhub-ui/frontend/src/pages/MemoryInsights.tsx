import React, { useState } from 'react';
import { api } from '@/api/client';
import { ErrorState, SkLines } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { MemoryAccessLog, MemoryUsage } from '@/types';
import { fmtDateTime } from '@/utils/format';

const Loading: React.FC = () => <div className="card"><SkLines lines={4} /></div>;

const howLabel = (eventType: string, actorType?: string | null) => {
  if (actorType === 'dashboard') return eventType === 'memory.read' ? 'Memory detail' : eventType;
  const toolNames: Record<string, string> = {
    'memory.served': 'search_memory',
    'memory.read': 'read_memory',
    'memory.write': 'write_memory',
    'memory.update': 'update_memory',
    'memory.delete': 'delete_memory',
  };
  return toolNames[eventType] ?? eventType;
};

const readerLabel = (actor: string | null, driver: string | null) => {
  if (driver && actor && driver !== actor) return `${driver} · for ${actor}`;
  return driver ?? actor ?? 'Unknown actor';
};

export const AccessLogPanel: React.FC<{ id: string; preview?: boolean; onViewAll?: () => void }> = ({ id, preview = false, onViewAll }) => {
  const [page, setPage] = useState(1);
  const { data, error, loading, reload } = useApi<MemoryAccessLog>(() => api.memoryAccessLog(id, page), [id, page]);
  if (loading && !data) return <Loading />;
  if ((error as { status?: number } | null)?.status === 403) return <div className="card">Access activity is not available for this memory.</div>;
  if (error) return <ErrorState error={error} onRetry={reload} />;

  const events = preview ? (data?.items ?? []).slice(0, 5) : data?.items ?? [];
  return (
    <section className="card">
      <div className="ch">
        <h2 data-h="3">Access log</h2>
        {preview && onViewAll ? (
          <button type="button" className="link-btn sm" onClick={onViewAll}>Who read this memory · 30 days</button>
        ) : null}
      </div>
      {events.length ? (
        <div className="tbl-scroll">
          <table className="tbl" style={{ minWidth: 620 }}>
            <thead><tr><th>When</th><th>Reader</th><th>How</th><th>Purpose</th></tr></thead>
            <tbody>
              {events.map((event) => (
                <tr key={event.id}>
                  <td className="mono sm">{fmtDateTime(event.timestamp)}</td>
                  <td>{readerLabel(event.actor_id, event.driver_id)}</td>
                  <td className="mono sm">{howLabel(event.event_type, event.actor_type)}</td>
                  <td>{event.actor_type === 'dashboard' ? 'dashboard' : 'agent'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className="muted">No recorded access yet.</p>}
      {!preview && data && data.total > data.per_page && (
        <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginTop: 12 }}>
          <button className="btn bs" type="button" disabled={page <= 1} onClick={() => setPage((n) => n - 1)}>Previous</button>
          <span className="sm">Page {page} of {Math.ceil(data.total / data.per_page)}</span>
          <button className="btn bs" type="button" disabled={page * data.per_page >= data.total} onClick={() => setPage((n) => n + 1)}>Next</button>
        </div>
      )}
    </section>
  );
};

export const AgentUsageCard: React.FC<{ id: string }> = ({ id }) => {
  const { data, error, loading, reload } = useApi<MemoryUsage>(() => api.memoryUsage(id, 30), [id]);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorState error={error} onRetry={reload} />;
  const acted = data?.used ?? 0;
  const rate = data?.use_rate;
  return (
    <section className="card">
      <h2 data-h="3" style={{ marginBottom: 12 }}>Agent usage · 30 d</h2>
      <dl className="kv">
        <dt>Served in search</dt><dd>{data?.served ?? 0}</dd>
        <dt>Acted on</dt><dd>{acted}{rate == null ? '' : ` (${Math.round(rate * 100)}%)`}</dd>
      </dl>
      <p className="hint" style={{ marginBottom: 0 }}>Based on recorded audit events for the last 30 days.</p>
    </section>
  );
};

export const MemoryInsights: React.FC<{ id: string; tab: string }> = ({ id, tab }) => {
  if (tab === 'access') return <AccessLogPanel id={id} />;
  return null;
};
