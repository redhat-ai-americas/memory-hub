import React, { useEffect, useState } from 'react';
import { auditApi } from '@/api/audit';
import { Modal, ScopeLabel } from '@/components/ui';
import { buildHash, navigate, type HashRoute } from '@/hooks/useHashRoute';
import type { AuditCatalogue, AuditDecision, AuditEvent, AuditEventType } from '@/types';
import { fmtMonthDay, fmtTime, fmtUtc } from '@/utils/format';

/**
 * Audit building blocks shared by My activity (#718) and Audit & forensics
 * (#732): the event catalogue, the filters (period, event type, decision) and
 * how they live in the URL, and how an event is drawn (time, operation,
 * scope, decision, details). Pages decide which events they ask for; these
 * helpers never filter rows themselves.
 */

/* ----------------------------------------------------------- catalogue */

let catalogue: Promise<AuditCatalogue> | null = null;

/** The event catalogue (#758), fetched once per page load. */
export const useAuditCatalogue = (): AuditEventType[] | null => {
  const [items, setItems] = useState<AuditEventType[] | null>(null);
  useEffect(() => {
    let live = true;
    catalogue ??= auditApi.eventTypes().catch((e) => {
      catalogue = null;
      throw e;
    });
    catalogue.then((c) => live && setItems(c.items)).catch(() => live && setItems([]));
    return () => {
      live = false;
    };
  }, []);
  return items;
};

/** For tests: forget the cached catalogue. */
export const resetAuditCatalogue = () => {
  catalogue = null;
};

export const eventLabel = (types: AuditEventType[] | null, name: string, fallback?: string) =>
  types?.find((t) => t.name === name)?.label ?? fallback ?? name;

/* ------------------------------------------------------------- filters */

export const PERIODS = [
  { days: 1, label: 'Last 24 hours', short: '24 h' },
  { days: 7, label: 'Last 7 days', short: '7 d' },
  { days: 30, label: 'Last 30 days', short: '30 d' },
  { days: 90, label: 'Last 90 days', short: '90 d' },
  { days: 365, label: 'Last 12 months', short: '12 mo' },
];

export interface AuditFilters {
  days: number;
  /** An event type name, `domain:<domain>` for a whole domain, or '' for all. */
  type: string;
  decision: AuditDecision | '';
}

/** Filters as they live in the URL: `days`, `type`, `decision`. */
export const readAuditFilters = (params: URLSearchParams, defaultDays: number): AuditFilters => {
  const days = Number(params.get('days'));
  const decision = params.get('decision');
  return {
    days: PERIODS.some((p) => p.days === days) ? days : defaultDays,
    type: params.get('type') ?? '',
    decision: decision === 'allowed' || decision === 'denied' ? decision : '',
  };
};

/** Change one URL parameter (dropping it when empty or the default) and reset paging. */
export const setRouteParam = (route: HashRoute, key: string, value: string | undefined, drop: string[] = ['page', 'cursor']) => {
  const next = new URLSearchParams(route.params);
  if (value) next.set(key, value);
  else next.delete(key);
  drop.forEach((k) => next.delete(k));
  navigate(route.path, next, { replace: true });
};

/** The `event_type` values a type filter asks the server for. */
export const eventTypesFor = (type: string, types: AuditEventType[] | null): string[] | undefined => {
  if (!type) return undefined;
  if (type.startsWith('domain:')) {
    const domain = type.slice('domain:'.length);
    const names = (types ?? []).filter((t) => t.domain === domain).map((t) => t.name);
    return names.length ? names : undefined;
  }
  return [type];
};

const byDomain = (types: AuditEventType[]) => {
  const groups = new Map<string, { label: string; items: AuditEventType[] }>();
  types.forEach((t) => {
    const g = groups.get(t.domain) ?? { label: t.domain_label, items: [] };
    g.items.push(t);
    groups.set(t.domain, g);
  });
  return [...groups.entries()];
};

export const FilterSelect: React.FC<{ id: string; label: string; value: string; onChange: (v: string) => void; children: React.ReactNode }> = ({
  id,
  label,
  value,
  onChange,
  children,
}) => (
  <>
    <label htmlFor={id} className="vh">
      {label}
    </label>
    <select id={id} className="in auto" value={value} onChange={(e) => onChange(e.target.value)}>
      {children}
    </select>
  </>
);

/** Period, event type (grouped by domain) and decision, written to the URL. */
export const AuditFilterBar: React.FC<{
  route: HashRoute;
  filters: AuditFilters;
  types: AuditEventType[] | null;
  defaultDays: number;
  /** The longest period the tenant keeps for this view. */
  maxDays?: number;
  /** Domains this view can show; others are left out of the type filter. */
  domains?: string[];
  idPrefix: string;
  children?: React.ReactNode;
}> = ({ route, filters, types, defaultDays, maxDays, domains, idPrefix, children }) => {
  const shown = (types ?? []).filter((t) => !domains || domains.includes(t.domain));
  return (
    <div className="filters" role="group" aria-label="Filters">
      <FilterSelect id={`${idPrefix}-period`} label="Period" value={String(filters.days)} onChange={(v) => setRouteParam(route, 'days', Number(v) === defaultDays ? undefined : v)}>
        {PERIODS.filter((p) => !maxDays || p.days <= maxDays || p.days === filters.days).map((p) => (
          <option key={p.days} value={p.days}>
            {p.label}
          </option>
        ))}
      </FilterSelect>
      <FilterSelect id={`${idPrefix}-type`} label="Event type" value={filters.type} onChange={(v) => setRouteParam(route, 'type', v || undefined)}>
        <option value="">Events: all</option>
        {byDomain(shown).map(([domain, g]) => (
          <optgroup key={domain} label={g.label}>
            <option value={`domain:${domain}`}>All {g.label.toLowerCase()}</option>
            {g.items.map((t) => (
              <option key={t.name} value={t.name}>
                {t.label}
              </option>
            ))}
          </optgroup>
        ))}
      </FilterSelect>
      <FilterSelect id={`${idPrefix}-decision`} label="Decision" value={filters.decision} onChange={(v) => setRouteParam(route, 'decision', v || undefined)}>
        <option value="">Decision: all</option>
        <option value="allowed">Decision: allowed</option>
        <option value="denied">Decision: denied</option>
      </FilterSelect>
      {children}
    </div>
  );
};

/* -------------------------------------------------------------- events */

/** What both audit views return for an event; My activity adds the memory's stub. */
export type AuditRow = Pick<AuditEvent, 'id' | 'timestamp' | 'event_type' | 'operation' | 'actor_id' | 'driver_id' | 'scope' | 'owner_id' | 'memory_id' | 'decision' | 'metadata'> & {
  memory_stub?: string | null;
};

const RULES: Record<string, string> = {
  never_store: 'never-store preference',
};

/** Why a write was refused, when the event says (rule names only, never free text). */
export const blockedBy = (e: Pick<AuditEvent, 'metadata' | 'decision'>): string | null => {
  if (e.decision !== 'denied') return null;
  const m = e.metadata ?? {};
  const rule = typeof m.rule === 'string' ? m.rule : null;
  if (rule) return RULES[rule] ?? rule.replace(/_/g, ' ');
  return typeof m.blocked_by === 'string' ? m.blocked_by.replace(/_/g, ' ') : null;
};

export const Decision: React.FC<{ e: Pick<AuditEvent, 'metadata' | 'decision'> }> = ({ e }) => {
  if (e.decision !== 'denied') return <span className="ok">● Allowed</span>;
  const rule = blockedBy(e);
  return <span className="err">● Denied{rule ? ` · ${rule}` : ''}</span>;
};

export const EventTime: React.FC<{ at: string }> = ({ at }) =>
  new Date(at).toDateString() === new Date().toDateString() ? (
    <span className="mono" title={fmtUtc(at) + ' UTC'}>
      {fmtTime(at).slice(0, 5)}
    </span>
  ) : (
    <span className="mono" title={fmtUtc(at) + ' UTC'}>
      {fmtMonthDay(at)}
      <span className="hint mono" style={{ display: 'block' }}>
        {fmtTime(at).slice(0, 5)}
      </span>
    </span>
  );

export const EventScope: React.FC<{ scope: string | null | undefined }> = ({ scope }) =>
  scope && !['session', 'tenant', 'all'].includes(scope) ? <ScopeLabel scope={scope}>{scope === 'user' ? 'Personal' : undefined}</ScopeLabel> : <span className="muted">{scope ?? '—'}</span>;

/** The memory an event is about, as a link when the viewer may open it. */
export const EventMemory: React.FC<{ e: Pick<AuditRow, 'memory_id' | 'memory_stub' | 'decision'> }> = ({ e }) => {
  if (!e.memory_id) return <span className="muted">—</span>;
  const text = e.memory_stub ?? `mem ${e.memory_id.slice(0, 8)}…`;
  return e.decision === 'denied' ? <span className="sm">{text}</span> : <a href={buildHash(`/memory/${e.memory_id}`)}>{text}</a>;
};

/** Every field of one event, including its (already redacted) metadata. */
export const EventFields: React.FC<{ e: AuditRow }> = ({ e }) => {
  const meta = Object.entries(e.metadata ?? {});
  return (
    <dl className="dl" style={{ marginTop: 10 }} data-testid="event-detail">
      <dt>Event</dt>
      <dd className="mono">
        {e.event_type} · #{e.id}
      </dd>
      <dt>Time</dt>
      <dd className="mono">{fmtUtc(e.timestamp)} UTC</dd>
      <dt>Actor</dt>
      <dd className="mono">{e.actor_id}</dd>
      <dt>On behalf of</dt>
      <dd className="mono">{e.driver_id && e.driver_id !== e.actor_id ? e.driver_id : '—'}</dd>
      <dt>Scope</dt>
      <dd>
        <EventScope scope={e.scope} />
      </dd>
      <dt>Owner</dt>
      <dd className="mono">{e.owner_id ?? <span className="muted">not shown</span>}</dd>
      <dt>Memory</dt>
      <dd>
        <EventMemory e={e} />
      </dd>
      <dt>Decision</dt>
      <dd>
        <Decision e={e} />
      </dd>
      {meta.length > 0 && (
        <>
          <dt>Details</dt>
          <dd>
            {meta.map(([k, v]) => (
              <div key={k} className="mono sm" style={{ overflowWrap: 'anywhere' }}>
                <span className="muted">{k}:</span> {typeof v === 'string' ? v : JSON.stringify(v)}
              </div>
            ))}
          </dd>
        </>
      )}
    </dl>
  );
};

/** One event in a dialog. */
export const EventDetail: React.FC<{ e: AuditRow; types: AuditEventType[] | null; onClose: () => void; children?: React.ReactNode }> = ({ e, types, onClose, children }) => (
  <Modal title={eventLabel(types, e.event_type, e.operation)} onClose={onClose} wide>
    <EventFields e={e} />
    {children}
  </Modal>
);

/** Download rows as JSON Lines. */
export const downloadJsonl = (rows: unknown[], name: string) => {
  const blob = new Blob([rows.map((r) => JSON.stringify(r)).join('\n')], { type: 'application/x-ndjson' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
};
