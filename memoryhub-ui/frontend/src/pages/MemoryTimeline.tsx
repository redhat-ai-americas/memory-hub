import React, { useMemo } from 'react';
import { api } from '@/api/client';
import { useApp } from '@/components/Shell';
import { Empty, ErrorState, Seg, SkLines } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { HashRoute } from '@/hooks/useHashRoute';
import type { TimelineBucket, TimelineField, TimelineParams, TimelineResponse } from '@/types';
import { browseParams } from '@/utils/browse';
import { fmtInt } from '@/utils/format';

/**
 * The timeline view of the Memory browser: how many of the table's memories
 * were created (or last updated) per day, week or month, in UTC. It counts
 * exactly the table's selection, with the same tab, search and filters
 * (GET /api/memories/timeline), so hidden memories are never counted.
 * Choosing a period narrows the table to it.
 */

const DAY = 86_400_000;
const CHART_H = 180;

const BUCKETS: { value: TimelineBucket; label: string }[] = [
  { value: 'day', label: 'Day' },
  { value: 'week', label: 'Week' },
  { value: 'month', label: 'Month' },
];
const FIELDS: { value: TimelineField; label: string }[] = [
  { value: 'created', label: 'Created' },
  { value: 'updated', label: 'Last updated' },
];

const iso = (t: number) => new Date(t).toISOString().slice(0, 10);
const parse = (d: string) => Date.parse(`${d.slice(0, 10)}T00:00:00Z`);

/** The first day after a period that starts on `start`. */
export const nextPeriod = (start: number, bucket: TimelineBucket): number => {
  if (bucket === 'day') return start + DAY;
  if (bucket === 'week') return start + 7 * DAY;
  const d = new Date(start);
  return Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1);
};

/** Every period from the first to the last one returned, empty ones included (the server skips them). */
export const fillPeriods = (data: TimelineResponse): { start: string; end: string; count: number }[] => {
  if (!data.buckets.length) return [];
  const counts = new Map(data.buckets.map((b) => [b.start.slice(0, 10), b.count]));
  const last = parse(data.buckets[data.buckets.length - 1].start);
  const out: { start: string; end: string; count: number }[] = [];
  for (let t = parse(data.buckets[0].start); t <= last; t = nextPeriod(t, data.bucket)) {
    out.push({ start: iso(t), end: iso(nextPeriod(t, data.bucket) - DAY), count: counts.get(iso(t)) ?? 0 });
  }
  return out;
};

const periodLabel = (start: string, end: string, bucket: TimelineBucket) => {
  const opts: Intl.DateTimeFormatOptions = { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' };
  if (bucket === 'day') return new Date(parse(start)).toLocaleDateString(undefined, opts);
  if (bucket === 'month') return new Date(parse(start)).toLocaleDateString(undefined, { timeZone: 'UTC', month: 'long', year: 'numeric' });
  return `${new Date(parse(start)).toLocaleDateString(undefined, opts)} – ${new Date(parse(end)).toLocaleDateString(undefined, opts)}`;
};

const MemoryTimeline: React.FC<{
  route: HashRoute;
  setParams: (changes: Record<string, string | number | string[] | undefined>, resetPage?: boolean) => void;
}> = ({ route, setParams }) => {
  const { standby } = useApp();
  const p = route.params;
  const bucket: TimelineBucket = p.get('tbucket') === 'week' || p.get('tbucket') === 'month' ? (p.get('tbucket') as TimelineBucket) : 'day';
  const field: TimelineField = p.get('tfield') === 'updated' ? 'updated' : 'created';
  // The table's filters without its paging and sort.
  const { sort: _sort, order: _order, page: _page, per_page: _per, ...filters } = browseParams(p);
  const params: TimelineParams = { ...filters, bucket, field };
  const key = JSON.stringify(params);
  const { data, error, loading, reload } = useApi<{ key: string; response: TimelineResponse }>(
    async () => ({ key, response: await api.timeline(params) }),
    [key],
    standby ? 5000 : null,
  );
  const response = data?.key === key ? data.response : null;
  const periods = useMemo(() => (response ? fillPeriods(response) : []), [response]);
  const max = Math.max(1, ...periods.map((x) => x.count));
  const narrows = field === 'created';

  return (
    <section className="card" style={{ padding: '18px 20px' }} aria-label="Timeline">
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center', marginBottom: 16 }}>
        <h2 data-h="3" style={{ marginRight: 'auto' }}>
          {response ? `${fmtInt(response.total)} ${response.total === 1 ? 'memory' : 'memories'}` : 'Memories'} by {field === 'created' ? 'creation' : 'last update'}
        </h2>
        <Seg label="Count memories by" value={field} options={FIELDS} onChange={(v) => setParams({ tfield: v === 'created' ? '' : v }, false)} />
        <Seg label="Period" value={bucket} options={BUCKETS} onChange={(v) => setParams({ tbucket: v === 'day' ? '' : v }, false)} />
      </div>
      {error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : loading && !response ? (
        <SkLines lines={6} />
      ) : !response || periods.length === 0 ? (
        <Empty title="No memories in this selection">Change the tab, search or filters to see how the selection grew over time.</Empty>
      ) : (
        <>
          <div
            role="list"
            aria-label={`Memories per ${bucket}, UTC`}
            style={{ display: 'flex', alignItems: 'flex-end', gap: periods.length > 60 ? 1 : 3, height: CHART_H, borderBottom: '1px solid #d2d2d2', overflowX: 'auto' }}
          >
            {periods.map((x) => {
              const label = `${periodLabel(x.start, x.end, bucket)}: ${fmtInt(x.count)} ${x.count === 1 ? 'memory' : 'memories'}`;
              const bar = (
                <span
                  style={{
                    display: 'block',
                    width: '100%',
                    height: `${x.count ? Math.max(3, Math.round((x.count / max) * (CHART_H - 8))) : 0}px`,
                    background: x.count ? '#0066cc' : 'transparent',
                    borderRadius: '2px 2px 0 0',
                  }}
                />
              );
              return (
                <div role="listitem" key={x.start} style={{ flex: '1 1 0', minWidth: 6, maxWidth: 48, height: '100%', display: 'flex', alignItems: 'flex-end' }}>
                  {narrows && x.count > 0 ? (
                    <button
                      type="button"
                      className="tl-bar"
                      title={`${label} — show them in the table`}
                      aria-label={`${label}. Show them in the table`}
                      style={{ all: 'unset', cursor: 'pointer', width: '100%', height: '100%', display: 'flex', alignItems: 'flex-end' }}
                      onClick={() => setParams({ from: x.start, to: x.end, view: '' })}
                    >
                      {bar}
                    </button>
                  ) : (
                    <span title={label} aria-label={label} style={{ width: '100%', height: '100%', display: 'flex', alignItems: 'flex-end' }}>
                      {bar}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 6 }} className="sm muted">
            <span>{periodLabel(periods[0].start, periods[0].end, bucket)}</span>
            <span>{periodLabel(periods[periods.length - 1].start, periods[periods.length - 1].end, bucket)}</span>
          </div>
          <p className="sm muted" style={{ marginTop: 12 }}>
            Periods are in UTC. Highest: {fmtInt(max)} in one {bucket}.
            {narrows ? ' Choose a bar to show those memories in the table.' : ' Narrowing the table works on creation dates; switch to Created to choose a period.'}
            {response.truncated && ' Only the most recent periods are shown; choose a longer period to see all of them.'}
          </p>
        </>
      )}
    </section>
  );
};

export default MemoryTimeline;
