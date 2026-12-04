import React from 'react';
import { ScopeLabel, Tokens } from '@/components/ui';
import type { SearchHit, SearchResult, SearchSignal, SignalScore } from '@/types/search';
import { truncate } from '@/utils/format';
import { memoryHref } from '../common';
import { signalMeta, stubReason, type SearchForm } from './model';

/** How much each signal contributed to the fused score, widest first. */
export const SignalBars: React.FC<{ signals: Partial<Record<SearchSignal, SignalScore>>; label: string }> = ({ signals, label }) => {
  const rows = Object.entries(signals)
    .filter((e): e is [SearchSignal, SignalScore] => Boolean(e[1]))
    .sort((a, b) => b[1].contribution - a[1].contribution);
  const total = rows.reduce((sum, [, s]) => sum + s.contribution, 0) || 1;
  if (!rows.length) return null;
  return (
    <div className="sig" role="img" aria-label={`${label}: ${rows.map(([k, s]) => `${signalMeta(k).label} rank ${s.rank}`).join(', ')}`}>
      <span className="sig-bar">
        {rows.map(([k, s]) => (
          <i key={k} style={{ width: `${(s.contribution / total) * 100}%`, background: signalMeta(k).color }} title={`${signalMeta(k).label}: rank ${s.rank}, ${s.contribution.toFixed(4)}`} />
        ))}
      </span>
      <span className="sig-legend">
        {rows.map(([k, s]) => (
          <span key={k}>
            <i style={{ background: signalMeta(k).color }} />
            {signalMeta(k).label} <b>#{s.rank}</b>
          </span>
        ))}
      </span>
    </div>
  );
};

const HitHead: React.FC<{ hit: SearchHit; reason: string | null; children?: React.ReactNode }> = ({ hit, reason, children }) => (
  <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 6 }}>
    <ScopeLabel scope={hit.scope} />
    <span className="lbl g">{hit.delivery}</span>
    <span className="sm muted">{hit.scope === 'campaign' ? `campaign:${hit.scope_id ?? ''}` : hit.scope_id ?? hit.owner_id ?? ''}</span>
    {reason && <span className="lbl ylw">{reason}</span>}
    {hit.branch_type && <span className="lbl g">{hit.branch_type}</span>}
    {hit.reranked && <span className="lbl blue">reranked</span>}
    {hit.historical && (
      <span className="lbl ylw" title={hit.relevant_until ? `Relevant until ${hit.relevant_until}` : undefined}>
        historical
      </span>
    )}
    {hit.temporal_status === 'expired' && !hit.historical && <span className="lbl ylw">expired</span>}
    {children}
  </div>
);

const HitText: React.FC<{ hit: SearchHit }> = ({ hit }) => (
  <a href={memoryHref(hit.id)} style={{ fontWeight: 500, textDecoration: 'none', color: '#151515' }}>
    {hit.delivery === 'full' && hit.content ? hit.content : truncate(hit.stub, 80)}
    {hit.content_truncated && <span className="hint"> (content continues in read_memory)</span>}
  </a>
);

const num = (v: number | null | undefined, digits = 2) => (v === null || v === undefined ? null : v.toFixed(digits));

export const ResultRow: React.FC<{ r: SearchResult; mode: SearchForm['mode']; expected?: boolean; onToggleExpected?: (id: string) => void }> = ({ r, mode, expected, onToggleExpected }) => (
  <div className={`res ${expected ? 'exp' : ''}`}>
    <span className="rk">{r.rank}</span>
    <div style={{ flex: 1, minWidth: 0 }}>
      <HitHead hit={r} reason={stubReason(r, mode)}>
        {onToggleExpected && <button type="button" className={`star ${expected ? 'on' : ''}`} aria-pressed={Boolean(expected)}
          title={expected ? 'Expected — click to unmark' : 'Mark as a memory this query should return'}
          onClick={() => onToggleExpected(r.id)} style={{ marginLeft: 'auto' }}>
          {expected ? '★ expected' : '☆ expected'}
        </button>}
      </HitHead>
      <HitText hit={r} />
      <div className="sc">
        {r.top_signal && (
          <span>
            ranked by <b>{signalMeta(r.top_signal).label.toLowerCase()}</b>
          </span>
        )}
        {num(r.scores.rrf, 4) && (
          <span>
            RRF <b>{num(r.scores.rrf, 4)}</b>
          </span>
        )}
        <span>
          relevance <b>{num(r.scores.relevance)}</b>
        </span>
        <span>
          weight <b>{num(r.scores.weight)}</b>
        </span>
        <span>
          <b>
            <Tokens n={r.tokens} />
          </b>
        </span>
      </div>
      <SignalBars signals={r.signals} label={`Rank ${r.rank} signals`} />
      {r.branches.length > 0 && (
        <div className="branches">
          {r.branches.map((b) => (
            <div key={b.id} className="branch">
              <HitHead hit={b} reason={b.delivery === 'stub' ? 'stub' : null} />
              <HitText hit={b} />
            </div>
          ))}
        </div>
      )}
    </div>
  </div>
);

/** Ranked results with the trailing stubs folded, as an agent's context reads them. */
export const ResultList: React.FC<{ results: SearchResult[]; mode: SearchForm['mode']; expanded: boolean; onExpand: () => void; expected?: Set<string>; onToggleExpected?: (id: string) => void }> = ({
  results,
  mode,
  expanded,
  onExpand,
  expected,
  onToggleExpected,
}) => {
  const firstRank = results[0]?.rank ?? 1;
  const lastFull = Math.max(firstRank + 4, ...results.filter((r) => r.delivery === 'full').map((r) => r.rank));
  const shown = expanded ? results : results.filter((r) => r.rank <= lastFull);
  const hidden = results.length - shown.length;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {shown.map((r) => (
        <ResultRow key={r.id} r={r} mode={mode} expected={expected?.has(r.id)} onToggleExpected={onToggleExpected} />
      ))}
      {hidden > 0 && (
        <div className="dashed muted">
          + {hidden} stub result{hidden === 1 ? '' : 's'} (id, scope and first 80 characters) —{' '}
          <button type="button" className="link-btn" onClick={onExpand}>
            show
          </button>{' '}
          them. An agent loads their content with <span className="mono">read_memory</span>.
        </div>
      )}
    </div>
  );
};
