import React, { useState } from 'react';
import { auditApi } from '@/api/audit';
import {
  AuditFilterBar,
  Decision,
  EventDetail,
  EventMemory,
  EventScope,
  EventTime,
  PERIODS,
  blockedBy,
  downloadJsonl,
  eventLabel,
  eventTypesFor,
  readAuditFilters,
  setRouteParam,
  useAuditCatalogue,
} from '@/components/audit';
import { Hub, useApp } from '@/components/Shell';
import { Empty, ErrorState, Icon, Pager, Sk, SkLines, SkTable, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash, type HashRoute } from '@/hooks/useHashRoute';
import type { AuditEvent, AuditResponse, MyReads } from '@/types';
import { errorMessage, fmtInt, fmtMonthDay, fmtTime } from '@/utils/format';

type View = 'log' | 'reads' | 'jobs' | 'checks' | 'incidents';
const PER_PAGE = 25;
const DEFAULT_DAYS = 7;
const EXPORT_PAGES = 25;

/**
 * My activity (#718): what the person and their agents did, what others did on
 * the person's own requests and memories, and who read their memories. Read
 * from the audit log through `/api/audit` and `/api/me/reads` (#758); the
 * tenant's audit retention caps the period (#766). Admins have Audit &
 * forensics instead and never see one person's activity.
 */
const MyActivity: React.FC<{ route: HashRoute }> = ({ route }) => {
  const toast = useToast();
  const filters = readAuditFilters(route.params, DEFAULT_DAYS);
  const types = useAuditCatalogue();
  const reads = useApi<MyReads>(() => auditApi.myReads(90, 'others'), []);

  const exportMine = async () => {
    try {
      const all: AuditEvent[] = [];
      for (let page = 1; page <= EXPORT_PAGES; page += 1) {
        const res = await auditApi.myActivity({ days: filters.days, event_type: eventTypesFor(filters.type, types), decision: filters.decision || undefined, page, per_page: 200 });
        all.push(...res.items);
        if (all.length >= res.total || res.items.length === 0) break;
      }
      downloadJsonl(all, `memoryhub-my-activity-${new Date().toISOString().slice(0, 10)}.jsonl`);
      toast(`Exported ${fmtInt(all.length)} events.`);
    } catch (e) {
      toast(errorMessage(e), 'err');
    }
  };

  const views: { value: View; label: string; render: () => React.ReactNode }[] = [
    { value: 'log', label: 'Activity log', render: () => <ActivityLog route={route} /> },
    { value: 'reads', label: 'Who read my memories', render: () => <WhoRead route={route} /> },
    { value: 'jobs', label: 'Background jobs', render: () => <RelatedActivity title="Background jobs" /> },
    { value: 'checks', label: 'Retrieval checks', render: () => <RelatedActivity title="Retrieval checks" /> },
    { value: 'incidents', label: 'Incident notices', render: () => <IncidentNotices reads={reads.data} error={reads.error} loading={reads.loading} reload={reads.reload} /> },
  ];
  return (
    <Hub
      title="My activity"
      description="What you and your agents did, what others did on your requests and memories, and who read your memories. Not the tenant audit, and never other people's activity."
      actions={
        <button type="button" className="btn bs" onClick={exportMine}>
          Export
        </button>
      }
      route={route}
      fallback="log"
      views={views}
    />
  );
};

/** Retrieval operations have one owner; the integrated view needs its route and backend. */
const RelatedActivity: React.FC<{ title: string }> = ({ title }) => <div className="body">
  <section className="card"><h2 data-h="3">{title}</h2>
    <p className="sm muted">These records are maintained by Retrieval health &amp; operations. They will appear here when that screen is integrated.</p>
  </section>
</div>;

const IncidentNotices: React.FC<{ reads: MyReads | null; error: Error | null; loading: boolean; reload: () => void }> = ({ reads, error, loading, reload }) => {
  const events = (reads?.events ?? []).filter((event) => event.break_glass);
  return <div className="body"><section className="card" aria-label="Incident notices">
    <div className="ch"><h2 data-h="3">Incident notices</h2><span className="sm muted">Last 90 days</span></div>
    {error && !reads ? <ErrorState error={error} onRetry={reload} compact /> : loading && !reads ? <SkLines lines={3} />
      : events.length === 0 ? <Empty compact title="No incident access to your memories">An authorized incident read appears here and in your read history.</Empty>
        : events.map((event) => <div className="evrow" key={String(event.id)}>
          <span className="mono muted">{fmtMonthDay(event.timestamp)} {fmtTime(event.timestamp)}</span>
          <span style={{ flex: 1, minWidth: 0 }}><b>{event.actor_id}</b> opened <a href={buildHash(`/memory/${event.memory_id}`)}>{event.memory_stub || 'a memory'}</a> under incident access</span>
          <span className="lbl red">incident</span>
        </div>)}
    <div className="alert ok-a" style={{ marginTop: 14 }}><Icon.Shield stroke="#3d7317" style={{ flex: 'none' }} /><span>Every incident read of your memory is recorded.</span></div>
  </section></div>;
};

/* ------------------------------------------------------------------ */
/* Activity log                                                         */
/* ------------------------------------------------------------------ */

const ActivityLog: React.FC<{ route: HashRoute }> = ({ route }) => {
  const { me } = useApp();
  const self = me?.username ?? '';
  const types = useAuditCatalogue();
  const filters = readAuditFilters(route.params, DEFAULT_DAYS);
  const page = Math.max(1, Number(route.params.get('page')) || 1);
  const [open, setOpen] = useState<AuditEvent | null>(null);
  const eventTypes = eventTypesFor(filters.type, types);
  const ready = !filters.type || types !== null;

  const { data, error, loading, reload } = useApi<AuditResponse | null>(
    () =>
      ready
        ? auditApi.myActivity({ days: filters.days, event_type: eventTypes, decision: filters.decision || undefined, page, per_page: PER_PAGE })
        : Promise.resolve(null),
    [filters.days, filters.type, filters.decision, page, ready],
  );
  // Blocked writes of the period, whatever the filters: the rule that stopped each one.
  const blocked = useApi<AuditResponse>(() => auditApi.myActivity({ days: filters.days, event_type: ['memory.write'], decision: 'denied', per_page: 5 }), [filters.days]);
  // Whose identities are the person's (them and their agents): from the readers view.
  const ids = useApi<MyReads>(() => auditApi.myReads(1, 'others'), []);
  const mine = new Set(ids.data?.identities ?? [self]);
  const period = PERIODS.find((p) => p.days === (data?.retention_days ?? filters.days)) ?? PERIODS.find((p) => p.days === filters.days)!;
  const capped = data && data.retention_days < filters.days;
  const who = (e: AuditEvent) => {
    if (e.actor_id === self) return { name: me?.name || self, note: e.metadata?.origin === 'dashboard' ? 'you · dashboard' : 'you' };
    if (mine.has(e.actor_id) || e.driver_id === self) return { name: e.actor_id, note: 'your agent' };
    return { name: e.actor_id, note: 'on your request or memory' };
  };
  const filtered = Boolean(filters.type || filters.decision);
  const actorMax = Math.max(1, ...(data?.by_actor ?? []).map((row) => row.count));

  return (
    <div className="body">
      <AuditFilterBar route={route} filters={filters} types={types} defaultDays={DEFAULT_DAYS} idPrefix="al" />
      {capped && (
        <div className="alert" role="status">
          <span className="sm">Your tenant keeps personal activity for {data.retention_days} days, so this shows the last {data.retention_days} days.</span>
        </div>
      )}
      {error && !data ? (
        <div className="card">
          <ErrorState error={error} onRetry={reload} />
        </div>
      ) : (
        <>
          <div className="grid-kpi">
            <Kpi label={`Events · ${period.short}`} value={data ? data.total : null} sub={filtered ? 'matching the filters' : 'you, your agents and others on your items'} />
            <Kpi label={`Denied · ${period.short}`} value={data ? data.denied_total : null} sub="nothing was changed" />
            <Kpi label={`Blocked writes · ${period.short}`} value={blocked.data ? blocked.data.total : null} sub="refused by a rule or your preferences" />
          </div>
          <div className="row-wrap">
            <section className="card" style={{ flex: '999 1 620px', minWidth: 0, padding: '8px 12px 4px' }} aria-label="Activity log">
              {(loading || !ready) && !data ? (
                <SkTable rows={6} cols={6} />
              ) : !data || data.items.length === 0 ? (
                <Empty compact title="Nothing in this period">
                  {filtered ? 'No events match these filters.' : 'What you and your agents do shows up here.'}
                </Empty>
              ) : (
                <>
                  <div className="scroll">
                    <table className="tbl" style={{ minWidth: 720 }}>
                      <thead>
                        <tr>
                          <th>Time</th>
                          <th>Who</th>
                          <th>Event</th>
                          <th>Memory</th>
                          <th>Scope</th>
                          <th>Decision</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.items.map((e) => {
                          const w = who(e);
                          return (
                            <tr key={String(e.id)} data-event={e.id}>
                              <td style={{ whiteSpace: 'nowrap' }}>
                                <EventTime at={e.timestamp} />
                              </td>
                              <td style={{ maxWidth: 160 }}>
                                {w.name}
                                <div className="hint">{w.note}</div>
                              </td>
                              <td>
                                <button type="button" className="btn bl sm" style={{ padding: 0, textAlign: 'left' }} onClick={() => setOpen(e)}>
                                  {eventLabel(types, e.event_type, e.operation)}
                                </button>
                              </td>
                              <td style={{ maxWidth: 220 }}>
                                <EventMemory e={e} />
                              </td>
                              <td>
                                <EventScope scope={e.scope} />
                              </td>
                              <td className="sm" style={{ whiteSpace: 'nowrap' }}>
                                <Decision e={e} />
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  <Pager page={page} perPage={PER_PAGE} total={data.total} onPage={(p) => setRouteParam(route, 'page', p > 1 ? String(p) : undefined, [])} noun="events" />
                </>
              )}
            </section>
            <aside className="col-side" style={{ flex: '1 1 300px' }}>
              <section className="card" aria-labelledby="actor-h">
                <h2 data-h="3" id="actor-h">By actor · {period.short}</h2>
                <p className="sm muted" style={{ margin: '6px 0 12px' }}>The full filtered period, including events on later pages.</p>
                {!data?.by_actor?.length ? <p className="sm muted">No activity in this selection.</p> : data.by_actor.map((row) => (
                  <div key={row.actor_id} className="evrow" style={{ display: 'block' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                      <span className="sm">{row.actor_id === self ? 'You' : row.actor_id}{mine.has(row.actor_id) && row.actor_id !== self ? ' · your agent' : ''}</span>
                      <b className="sm">{fmtInt(row.count)}</b>
                    </div>
                    <div aria-hidden="true" style={{ height: 6, borderRadius: 3, background: '#e7e7e7', marginTop: 5 }}>
                      <span style={{ display: 'block', height: '100%', width: `${Math.round(row.count / actorMax * 100)}%`, borderRadius: 3, background: '#0066cc' }} />
                    </div>
                  </div>
                ))}
                {!!data?.other_actor_events && <p className="sm muted">Other actors: {fmtInt(data.other_actor_events)} events</p>}
              </section>
              <section className="card" aria-labelledby="bw-h">
                <div className="ch">
                  <h2 data-h="3" id="bw-h">
                    Blocked writes
                  </h2>
                  <span className="lbl red">{blocked.data ? fmtInt(blocked.data.total) : '…'}</span>
                </div>
                <p className="sm" style={{ margin: '0 0 6px' }}>
                  Your agents tried to store something a rule or your preferences forbid. Nothing was saved.
                </p>
                {blocked.error ? (
                  <ErrorState error={blocked.error} onRetry={blocked.reload} compact />
                ) : !blocked.data ? (
                  <SkLines lines={2} />
                ) : (
                  blocked.data.items.map((e) => (
                    <div key={String(e.id)} className="evrow" style={{ alignItems: 'center' }} data-blocked={e.id}>
                      <span className="lbl red">{blockedBy(e) ?? 'policy'}</span>
                      <span className="sm">
                        {e.actor_id} · {fmtMonthDay(e.timestamp)}
                      </span>
                    </div>
                  ))
                )}
                <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginTop: 10 }}>
                  <a className="sm" href={buildHash('/curation')}>
                    Rules that apply to me
                  </a>
                  <a className="sm" href={buildHash('/preferences')}>
                    My never-store choices
                  </a>
                </div>
              </section>
              <section className="card" aria-labelledby="wa-h">
                <h2 data-h="3" id="wa-h">
                  Whose activity this is
                </h2>
                <p className="sm" style={{ margin: '10px 0 0' }}>
                  Yours and your agents&apos;, plus what others did on your requests and on memories you own: a reviewer&apos;s decision, a contradiction report, an Admin&apos;s
                  change to your agent.
                </p>
                <a className="sm" href={buildHash('/identities')} style={{ display: 'inline-block', marginTop: 10 }}>
                  Manage my agents
                </a>
              </section>
            </aside>
          </div>
        </>
      )}
      {open && <EventDetail e={open} types={types} onClose={() => setOpen(null)} />}
    </div>
  );
};

/* ------------------------------------------------------------------ */
/* Who read my memories                                                 */
/* ------------------------------------------------------------------ */

const READ_PERIODS = [1, 7, 30, 90];

const WhoRead: React.FC<{ route: HashRoute }> = ({ route }) => {
  const requested = Number(route.params.get('days'));
  const days = READ_PERIODS.includes(requested) ? requested : 30;
  const who = route.params.get('who') === 'all' ? 'all' : 'others';
  const { data, error, loading, reload } = useApi<MyReads>(() => auditApi.myReads(days, who), [days, who]);
  const summary = data?.summary;
  return (
    <div className="body">
      <div className="filters">
        <label htmlFor="wr-days" className="vh">
          Period
        </label>
        <select id="wr-days" className="in auto" value={String(days)} onChange={(e) => setRouteParam(route, 'days', e.target.value === '30' ? undefined : e.target.value)}>
          {READ_PERIODS.map((d) => (
            <option key={d} value={d}>
              {PERIODS.find((p) => p.days === d)?.label}
            </option>
          ))}
        </select>
        <label className="check-pill">
          <input type="checkbox" checked={who === 'all'} onChange={(e) => setRouteParam(route, 'who', e.target.checked ? 'all' : undefined)} />
          Include my agents
        </label>
      </div>
      {error && !data ? (
        <div className="card">
          <ErrorState error={error} onRetry={reload} />
        </div>
      ) : loading && !data ? (
        <div className="card">
          <SkTable rows={6} cols={4} />
        </div>
      ) : (
        data && (
          <>
            <div className="grid-kpi">
              <Kpi label={`Reads by others · ${days === 1 ? '24 h' : `${days} d`}`} value={summary?.reads_by_others ?? null} sub="of memories you or your agents own" />
              <Kpi label="Reads of personal memory by others" value={summary?.personal_by_others ?? null} sub="a reviewer of your request, for example" />
            </div>
            <div className="row-wrap">
              <div className="col-main">
                <section className="card" aria-labelledby="rd-h">
                  <div className="ch">
                    <h2 data-h="3" id="rd-h">
                      Readers
                    </h2>
                    <span className="sm muted">{fmtInt(data.total)} events</span>
                  </div>
                  {data.readers.length === 0 ? (
                    <Empty compact title={who === 'others' ? 'Nobody else read your memories' : 'No reads of your memories'}>
                      {who === 'others' ? `In this period only you and your agents (${data.identities.join(', ')}) read them.` : 'No reads in this period.'}
                    </Empty>
                  ) : (
                    <div className="scroll">
                      <table className="tbl mid" style={{ minWidth: 520 }}>
                        <thead>
                          <tr>
                            <th>Reader</th>
                            <th>On behalf of</th>
                            <th>Memories</th>
                            <th>Reads</th>
                            <th>Last</th>
                          </tr>
                        </thead>
                        <tbody>
                          {data.readers.map((r) => (
                            <tr key={r.actor_id} data-reader={r.actor_id}>
                              <td>
                                {r.actor_id}
                                {r.yours && <span className="hint"> · your agent</span>}
                                {r.via_dashboard && <span className="hint"> · dashboard</span>}
                                {r.denied > 0 && (
                                  <span className="lbl red" style={{ marginLeft: 6 }}>
                                    {r.denied} denied
                                  </span>
                                )}
                              </td>
                              <td className="sm">{r.driver_id && r.driver_id !== r.actor_id ? r.driver_id : '—'}</td>
                              <td>{r.memories !== undefined ? fmtInt(r.memories) : '—'}</td>
                              <td>{fmtInt(r.count)}</td>
                              <td className="mono sm">{fmtMonthDay(r.last)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>
                <section className="card" aria-labelledby="re-h">
                  <h2 data-h="3" id="re-h" style={{ marginBottom: 6 }}>
                    Recent reads
                  </h2>
                  {data.events.length === 0 && <p className="sm muted">No reads in this period.</p>}
                  {data.events.map((e) => (
                    <div key={String(e.id)} className="evrow">
                      <span className="mono muted" style={{ width: 56, flex: 'none' }}>
                        {new Date(e.timestamp).toDateString() === new Date().toDateString() ? fmtTime(e.timestamp).slice(0, 5) : fmtMonthDay(e.timestamp)}
                      </span>
                      <span style={{ minWidth: 0, flex: 1 }}>
                        {e.actor_id} read <EventMemory e={{ memory_id: e.memory_id, memory_stub: e.memory_stub, decision: e.decision as AuditEvent['decision'] }} />
                        {e.decision === 'denied' && (
                          <span className="lbl red" style={{ marginLeft: 6 }}>
                            denied
                          </span>
                        )}
                      </span>
                    </div>
                  ))}
                </section>
              </div>
              <aside className="col-side">
                <section className="card" aria-labelledby="mu-h">
                  <h2 data-h="3" id="mu-h">
                    Most read memories
                  </h2>
                  <div style={{ display: 'flex', flexDirection: 'column', marginTop: 8 }}>
                    {data.top_memories.length === 0 && <p className="sm muted">Nothing read in this period.</p>}
                    {data.top_memories.map((m) => (
                      <div key={m.id} className="evrow">
                        <span className="sm muted" style={{ width: 28, flex: 'none' }}>
                          {m.count}
                        </span>
                        <a className="sm ellipsis" href={buildHash(`/memory/${m.id}`)} style={{ minWidth: 0 }}>
                          {m.stub}
                        </a>
                      </div>
                    ))}
                  </div>
                </section>
                <section className="card" aria-labelledby="yi-h">
                  <h2 data-h="3" id="yi-h">
                    Whose reads count as yours
                  </h2>
                  <p className="sm" style={{ margin: '10px 0 0' }}>
                    You and the agents registered to you: {data.identities.length ? data.identities.join(', ') : 'none yet'}. Turn on “Include my agents” to see their reads too.
                  </p>
                </section>
              </aside>
            </div>
          </>
        )
      )}
    </div>
  );
};

const Kpi: React.FC<{ label: string; value: number | null; sub: string }> = ({ label, value, sub }) => (
  <div className="card">
    <div className="sm">{label}</div>
    <div className="kpi">{value === null ? <Sk w={60} h={30} /> : fmtInt(value)}</div>
    <div className="sm muted">{sub}</div>
  </div>
);

export default MyActivity;
