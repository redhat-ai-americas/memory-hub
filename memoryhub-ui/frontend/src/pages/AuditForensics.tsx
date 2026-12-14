import React, { useEffect, useMemo, useState } from 'react';
import { adminAuditApi } from '@/api/audit';
import {
  AuditFilterBar,
  Decision,
  EventFields,
  EventScope,
  FilterSelect,
  downloadJsonl,
  eventLabel,
  eventTypesFor,
  readAuditFilters,
  setRouteParam,
  useAuditCatalogue,
} from '@/components/audit';
import { Hub, useApp } from '@/components/Shell';
import { Empty, ErrorState, Icon, SkLines, SkTable, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash, navigate, type HashRoute } from '@/hooks/useHashRoute';
import type { AdminAuditEvent, AdminAuditResponse, ForensicEvent, ForensicsResponse } from '@/types';
import { errorMessage, fmtInt, fmtMonthDay, fmtTime, fmtUtc } from '@/utils/format';

type View = 'log' | 'activity' | 'denied' | 'forensics' | 'grants' | 'retention';
const DEFAULT_DAYS = 7;
const PER_PAGE = 50;
const EXPORT_PAGES = 20;
/** What an Admin's audit never shows; the server enforces it, the page says it. */
const PRIVACY =
  'Only shared scopes you moderate, and only what service identities and you did. People, their personal memories and their own agents never appear here, not even as counts.';

/**
 * Audit & forensics (#732) for platform admins, on `/api/admin/audit` and
 * `/api/admin/audit/forensics`. The server decides what is visible (see
 * memoryhub_core.queries.admin_audit); this page filters, pages by cursor,
 * draws the timeline and the event, and reconstructs what an agent knew.
 */
const AuditForensics: React.FC<{ route: HashRoute }> = ({ route }) => {
  const views: { value: View; label: string; render: () => React.ReactNode }[] = [
    { value: 'log', label: 'Audit log', render: () => <AuditLog route={route} /> },
    { value: 'activity', label: 'Activity log', render: () => <OwnActivity route={route} /> },
    { value: 'denied', label: 'Denied only', render: () => <AuditLog route={route} denied /> },
    { value: 'forensics', label: 'Forensics', render: () => <Forensics route={route} /> },
    { value: 'grants', label: 'Incident grants', render: () => <MissingAuditContract title="Incident grants" description="An incident grant registry is not available from the Platform Admin audit API. Personal memory remains inaccessible here." /> },
    { value: 'retention', label: 'Retention', render: () => <RetentionView /> },
  ];
  return <Hub title="Audit & forensics" description={PRIVACY} route={route} fallback="log" views={views} />;
};

const OwnActivity: React.FC<{ route: HashRoute }> = ({ route }) => {
  const { me } = useApp();
  return me?.username ? <AuditLog route={route} ownActor={me.username} /> : <div className="body"><section className="card"><SkLines lines={3} /></section></div>;
};

const MissingAuditContract: React.FC<{ title: string; description: string }> = ({ title, description }) => <div className="body">
  <section className="card"><h2 data-h="3">{title}</h2><p className="sm muted">{description}</p></section>
</div>;

const RetentionView: React.FC = () => <div className="body"><section className="card">
  <h2 data-h="3">Audit retention</h2><p className="sm muted">The tenant's retention policy is managed in Tenant settings. The effective period is also shown above each audit log.</p>
  <a className="btn bs" href={buildHash('/settings')}>Open Tenant settings</a>
</section></div>;

/* ------------------------------------------------------------------ */
/* Audit log: filters, timeline, event                                  */
/* ------------------------------------------------------------------ */

const dayOf = (iso: string) => new Date(iso).toDateString();

const AuditLog: React.FC<{ route: HashRoute; denied?: boolean; ownActor?: string }> = ({ route, denied, ownActor }) => {
  const toast = useToast();
  const p = route.params;
  const types = useAuditCatalogue();
  const filters = readAuditFilters(p, DEFAULT_DAYS);
  const actor = ownActor ?? p.get('actor') ?? '';
  const scope = p.get('scope') ?? '';
  const memory = p.get('memory') ?? '';
  const sort = p.get('sort') === 'oldest' ? 'oldest' : 'newest';
  const selected = p.get('event');
  const actors = useApi(() => adminAuditApi.actors(), []);
  const eventTypes = eventTypesFor(filters.type, types);
  const ready = !filters.type || types !== null;
  const query = {
    days: filters.days,
    event_type: eventTypes,
    decision: denied ? ('denied' as const) : filters.decision || undefined,
    actor: actor || undefined,
    scope: scope || undefined,
    memory_id: memory || undefined,
    sort: sort as 'newest' | 'oldest',
  };
  const key = JSON.stringify(query);
  // Cursor paging: the cursors that led to this page, kept per filter set, so a
  // filter change starts at the first page and Back needs no offset.
  const [pager, setPager] = useState<{ key: string; cursors: string[] }>({ key, cursors: [] });
  const cursors = pager.key === key ? pager.cursors : [];
  const cursor = cursors.length ? cursors[cursors.length - 1] : undefined;
  const setCursors = (next: string[]) => setPager({ key, cursors: next });
  const { data, error, loading, reload } = useApi<AdminAuditResponse | null>(
    () => (ready ? adminAuditApi.log({ ...query, cursor, per_page: PER_PAGE }) : Promise.resolve(null)),
    [key, cursor, ready],
  );
  const items = data?.items ?? [];
  const open = items.find((e) => String(e.id) === selected) ?? null;
  const set = (k: string, v: string | undefined) => setRouteParam(route, k, v, ['event']);
  const pageNo = cursors.length + 1;
  const filtered = Boolean(filters.type || (!denied && filters.decision) || actor || scope || memory);
  const capped = data && data.retention_days < filters.days;

  const exportLog = async () => {
    try {
      const all: AdminAuditEvent[] = [];
      let next: string | undefined;
      for (let i = 0; i < EXPORT_PAGES; i += 1) {
        const res = await adminAuditApi.log({ ...query, cursor: next, per_page: 200 });
        all.push(...res.items);
        if (!res.next_cursor) break;
        next = res.next_cursor;
      }
      downloadJsonl(all, `memoryhub-audit-${new Date().toISOString().slice(0, 10)}.jsonl`);
      toast(`Exported ${fmtInt(all.length)} events: metadata only, never memory content.`);
    } catch (e) {
      toast(errorMessage(e), 'err');
    }
  };

  const rows: React.ReactNode[] = [];
  items.forEach((e, i) => {
    if (i === 0 || dayOf(items[i - 1].timestamp) !== dayOf(e.timestamp))
      rows.push(
        <tr key={`day-${e.id}`} className="day-row">
          <th colSpan={6} scope="colgroup" className="sm muted" style={{ background: 'var(--mh-surface-2, #fafafa)' }}>
            {new Date(e.timestamp).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' })}
          </th>
        </tr>,
      );
    rows.push(
      <tr
        key={e.id}
        data-event={e.id}
        className={`clickable ${open?.id === e.id ? 'is-sel' : ''}`}
        onClick={() => setRouteParam(route, 'event', String(e.id), [])}
        aria-selected={open?.id === e.id}
      >
        <td className="mono" style={{ whiteSpace: 'nowrap' }} title={`${fmtUtc(e.timestamp)} UTC`}>
          {fmtTime(e.timestamp)}
        </td>
        <td className="mono sm" style={{ maxWidth: 160, overflowWrap: 'anywhere' }}>
          {e.actor_id}
        </td>
        <td>
          <button type="button" className="btn bl sm" style={{ padding: 0, textAlign: 'left' }}>
            {eventLabel(types, e.event_type, e.operation)}
          </button>
        </td>
        <td className="mono sm">{e.memory_id ? `${e.memory_id.slice(0, 8)}…` : '—'}</td>
        <td>
          <EventScope scope={e.scope} />
        </td>
        <td className="sm" style={{ whiteSpace: 'nowrap' }}>
          <Decision e={e} />
        </td>
      </tr>,
    );
  });

  return (
    <div className="body">
      <AuditFilterBar route={route} filters={denied ? { ...filters, decision: 'denied' } : filters} types={types} defaultDays={DEFAULT_DAYS} idPrefix={denied ? 'dn' : 'al'}>
        {!ownActor && <FilterSelect id="al-actor" label="Actor" value={actor} onChange={(v) => set('actor', v || undefined)}>
          <option value="">Actor: any service identity</option>
          {(actors.data?.items ?? []).map((a) => (
            <option key={a.id} value={a.id}>
              {a.id}
            </option>
          ))}
          {actor && !(actors.data?.items ?? []).some((a) => a.id === actor) && <option value={actor}>{actor}</option>}
        </FilterSelect>}
        <FilterSelect id="al-scope" label="Scope" value={scope} onChange={(v) => set('scope', v || undefined)}>
          <option value="">Scope: all I moderate</option>
          {(data?.scopes ?? []).map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </FilterSelect>
        <FilterSelect id="al-sort" label="Order" value={sort} onChange={(v) => set('sort', v === 'newest' ? undefined : v)}>
          <option value="newest">Newest first</option>
          <option value="oldest">Oldest first</option>
        </FilterSelect>
        <button type="button" className="btn bs sm" onClick={exportLog} style={{ marginLeft: 'auto' }}>
          Export JSONL
        </button>
      </AuditFilterBar>
      {denied && <p className="sm muted" style={{ margin: 0 }}>Operations refused by access rules or curation policy. A denial never shows what was refused.</p>}
      {memory && (
        <div className="alert" role="status">
          <span className="sm">
            Events on memory <span className="mono">{memory}</span>.{' '}
            <button type="button" className="btn bl sm" style={{ padding: 0 }} onClick={() => set('memory', undefined)}>
              Show all memories
            </button>
          </span>
        </div>
      )}
      {capped && (
        <div className="alert" role="status">
          <span className="sm">This tenant keeps the audit log for {data.retention_days} days, so this shows the last {data.retention_days} days.</span>
        </div>
      )}
      <div className="row-wrap">
        <section className="card col-main" style={{ padding: 0, minWidth: 0 }} aria-label="Audit timeline">
          {error && !data ? (
            <ErrorState error={error} onRetry={reload} />
          ) : (loading || !ready) && !data ? (
            <SkTable rows={8} cols={6} />
          ) : items.length === 0 ? (
            <Empty title="No events match">{filtered ? 'Widen the period or clear a filter.' : 'Service identities have not touched shared memories in this period.'}</Empty>
          ) : (
            <>
              <div className="scroll">
                <table className="tbl" style={{ minWidth: 640 }}>
                  <thead>
                    <tr>
                      <th>Time</th>
                      <th>Actor</th>
                      <th>Event</th>
                      <th>Memory</th>
                      <th>Scope</th>
                      <th>Decision</th>
                    </tr>
                  </thead>
                  <tbody>{rows}</tbody>
                </table>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '14px 20px', fontSize: 14, gap: 10, flexWrap: 'wrap' }}>
                <span className="muted" data-testid="audit-count">
                  Page {pageNo} · {fmtInt(data!.total)}
                  {data!.total_capped ? '+' : ''} events
                </span>
                <span style={{ display: 'flex', gap: 6 }}>
                  <button
                    type="button"
                    className="btn bs sm"
                    disabled={cursors.length === 0}
                    onClick={() => setCursors(cursors.slice(0, -1))}
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    className="btn bs sm"
                    disabled={!data?.next_cursor}
                    onClick={() => data?.next_cursor && setCursors([...cursors, data.next_cursor])}
                  >
                    Next
                  </button>
                </span>
              </div>
            </>
          )}
        </section>
        <aside className="col-side" style={{ flex: '1 1 300px', maxWidth: 360 }}>
          <section className="card" aria-labelledby="ev-h">
            <h2 data-h="3" id="ev-h">
              {open ? eventLabel(types, open.event_type, open.operation) : 'Event'}
            </h2>
            {open ? (
              <>
                <EventFields e={open} />
                <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginTop: 12 }}>
                  <button type="button" className="btn bl sm" style={{ padding: 0 }} onClick={() => setRouteParam(route, 'actor', open.actor_id, ['event'])}>
                    Events by {open.actor_id}
                  </button>
                  {open.memory_id && (
                    <button type="button" className="btn bl sm" style={{ padding: 0 }} onClick={() => setRouteParam(route, 'memory', open.memory_id ?? undefined, ['event'])}>
                      Events on this memory
                    </button>
                  )}
                  {(actors.data?.items ?? []).some((a) => a.id === open.actor_id) && (
                    <a className="sm" href={buildHash(route.path, { view: 'forensics', actor: open.actor_id, at: open.timestamp })}>
                      What did {open.actor_id} know?
                    </a>
                  )}
                </div>
              </>
            ) : (
              <p className="sm muted" style={{ margin: '8px 0 0' }}>
                Select an event to see every field. Owners that are people are not shown, and details keep identifiers and outcomes only.
              </p>
            )}
          </section>
          <div className="alert ok-a">
            <Icon.Shield stroke="#3d7317" style={{ flex: 'none', marginTop: 1 }} />
            <div className="sm">{PRIVACY}</div>
          </div>
        </aside>
      </div>
    </div>
  );
};

/* ------------------------------------------------------------------ */
/* Forensics: what an agent knew                                        */
/* ------------------------------------------------------------------ */

const WINDOWS = [
  { hours: 1, label: '1 hour' },
  { hours: 6, label: '6 hours' },
  { hours: 24, label: '24 hours' },
  { hours: 168, label: '7 days' },
];

const localInput = (d: Date) => {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

const Forensics: React.FC<{ route: HashRoute }> = ({ route }) => {
  const p = route.params;
  const actors = useApi(() => adminAuditApi.actors(), []);
  const actor = p.get('actor') ?? '';
  const hours = WINDOWS.some((w) => String(w.hours) === p.get('hours')) ? Number(p.get('hours')) : 1;
  // `at` is the end of the window: an event time from the log, or now.
  const atParam = p.get('at');
  const end = useMemo(() => (atParam && !Number.isNaN(Date.parse(atParam)) ? new Date(Date.parse(atParam) + 60_000) : new Date()), [atParam]);
  const start = new Date(end.getTime() - hours * 3_600_000);
  const [atText, setAtText] = useState(localInput(end));
  useEffect(() => setAtText(localInput(end)), [end]);
  const set = (k: string, v: string | undefined) => {
    const next = new URLSearchParams(p);
    if (v) next.set(k, v);
    else next.delete(k);
    navigate(route.path, next, { replace: true });
  };
  const found = useApi<ForensicsResponse | null>(
    () => (actor ? adminAuditApi.forensics(actor, start.toISOString(), end.toISOString()) : Promise.resolve(null)),
    [actor, start.toISOString(), end.toISOString()],
  );
  const { error, loading, reload } = found;
  // Never show one agent's reconstruction under another agent's name.
  const data = found.data && found.data.actor === actor ? found.data : null;
  const served = data ? data.calls.reduce((n, c) => n + c.served.length, 0) : 0;
  const sessions = data ? [...new Set(data.calls.map((c) => c.session_id ?? '—'))] : [];

  return (
    <div className="body">
      <form
        className="filters"
        aria-label="Forensics"
        onSubmit={(e) => {
          e.preventDefault();
          const d = new Date(atText);
          if (!Number.isNaN(d.getTime())) set('at', d.toISOString());
        }}
      >
        <FilterSelect id="fx-actor" label="Agent or service" value={actor} onChange={(v) => set('actor', v || undefined)}>
          <option value="">Choose a service identity…</option>
          {(actors.data?.items ?? []).map((a) => (
            <option key={a.id} value={a.id}>
              {a.id}
            </option>
          ))}
        </FilterSelect>
        <label htmlFor="fx-at" className="sm">
          Up to
        </label>
        <input id="fx-at" type="datetime-local" className="in auto" value={atText} onChange={(e) => setAtText(e.target.value)} />
        <FilterSelect id="fx-window" label="Window" value={String(hours)} onChange={(v) => set('hours', v === '1' ? undefined : v)}>
          {WINDOWS.map((w) => (
            <option key={w.hours} value={w.hours}>
              Last {w.label}
            </option>
          ))}
        </FilterSelect>
        <button type="submit" className="btn bs">
          Reconstruct
        </button>
      </form>
      <p className="sm muted" style={{ margin: 0 }}>
        Only service identities no person owns can be investigated. A person&apos;s own agents, and memories outside the scopes you moderate, never appear.
      </p>

      {!actor ? (
        <div className="card">
          <Empty title="What did an agent know?">Choose a service identity and a moment. You get its sessions, each search call with the memories it was served, and its reads.</Empty>
        </div>
      ) : error && !data ? (
        <div className="card">
          <ErrorState error={error} onRetry={reload} />
        </div>
      ) : loading && !data ? (
        <div className="card">
          <SkLines lines={8} />
        </div>
      ) : (
        data && (
          <>
            <div className="grid-kpi">
              <Tile label="Search calls" value={data.calls.length} sub={`${fmtMonthDay(data.from)} ${fmtTime(data.from).slice(0, 5)} – ${fmtTime(data.to).slice(0, 5)}`} />
              <Tile label="Memories served" value={served} sub="by search, in rank order" />
              <Tile label="Reads" value={data.reads.length} sub="read in full afterwards or directly" />
              <Tile label="Sessions" value={data.sessions.length} sub={sessions.filter((s) => s !== '—').join(', ') || 'none registered in this window'} />
            </div>
            {data.truncated && (
              <div className="alert" role="status">
                <span className="sm">More events than one reconstruction shows: narrow the window.</span>
              </div>
            )}
            <div className="row-wrap">
              <section className="card col-main" aria-label="Search calls">
                <h2 data-h="3">What it was served</h2>
                {data.calls.length === 0 && <p className="sm muted">No search calls in this window.</p>}
                {data.calls.map((c) => (
                  <div key={c.query_id} className="evrow" style={{ display: 'block' }} data-call={c.query_id}>
                    <div className="sm">
                      <b className="mono">{fmtTime(c.at)}</b> · session <span className="mono">{c.session_id ?? 'not registered'}</span> · {c.served.length} served
                    </div>
                    <ol style={{ margin: '6px 0 0', paddingLeft: 22 }}>
                      {c.served.map((s) => (
                        <li key={s.id} className="sm">
                          <ForensicMemoryLine e={s} />
                        </li>
                      ))}
                    </ol>
                  </div>
                ))}
              </section>
              <aside className="col-side" style={{ flex: '1 1 300px' }}>
                <section className="card" aria-label="Reads">
                  <h2 data-h="3">Reads</h2>
                  {data.reads.length === 0 && <p className="sm muted">No reads in this window.</p>}
                  {data.reads.map((r) => (
                    <div key={r.id} className="evrow">
                      <span className="mono muted">{fmtTime(r.timestamp).slice(0, 5)}</span>
                      <span className="sm" style={{ minWidth: 0 }}>
                        <ForensicMemoryLine e={r} />
                      </span>
                    </div>
                  ))}
                </section>
                <section className="card" aria-label="Other events">
                  <h2 data-h="3">Other events</h2>
                  {data.events.length === 0 && <p className="sm muted">Nothing else in this window.</p>}
                  {data.events.map((e) => (
                    <div key={e.id} className="evrow">
                      <span className="mono muted">{fmtTime(e.timestamp).slice(0, 5)}</span>
                      <span className="sm">
                        {e.operation} · <Decision e={e} />
                      </span>
                    </div>
                  ))}
                  <a className="sm" href={buildHash(route.path, { actor })} style={{ display: 'inline-block', marginTop: 10 }}>
                    All events by {actor} in the log
                  </a>
                </section>
              </aside>
            </div>
          </>
        )
      )}
    </div>
  );
};

const ForensicMemoryLine: React.FC<{ e: ForensicEvent }> = ({ e }) => {
  const m = e.memory;
  const delivery = typeof e.metadata.delivery === 'string' ? e.metadata.delivery : null;
  return (
    <>
      {m ? (
        m.deleted ? (
          <span className="muted">{m.stub ?? m.id.slice(0, 8)} (deleted since)</span>
        ) : (
          <a href={buildHash(`/memory/${m.id}`)}>{m.stub ?? <span className="mono">{m.id.slice(0, 8)}…</span>}</a>
        )
      ) : (
        <span className="mono muted">{e.memory_id ? `${e.memory_id.slice(0, 8)}…` : '—'}</span>
      )}{' '}
      <EventScope scope={m?.scope ?? e.scope} />
      {m && <span className="hint"> · v{m.version}</span>}
      {delivery && <span className="hint"> · {delivery === 'full' ? 'full text' : 'stub'}</span>}
    </>
  );
};

const Tile: React.FC<{ label: string; value: number; sub: string }> = ({ label, value, sub }) => (
  <div className="card">
    <div className="sm">{label}</div>
    <div className="kpi">{fmtInt(value)}</div>
    <div className="sm muted ellipsis">{sub}</div>
  </div>
);

export default AuditForensics;
