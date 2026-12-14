import React from 'react';
import { Tokens } from '@/components/ui';
import type { SearchResponse } from '@/types/search';
import { SEARCH_MAX_RESULTS } from '@/types/search';
import { truncate } from '@/utils/format';
import { COMPARED, sameValue, type SearchForm } from './model';

const Column: React.FC<{ res: SearchResponse; other: Record<string, number>; side: 'A' | 'B' }> = ({ res, other, side }) => (
  <div style={{ flex: '1 1 260px', minWidth: 0 }}>
    <div className="sm b6" style={{ marginBottom: 6 }}>
      {side} · {res.returned} returned · {Math.round(res.total_ms)} ms · <Tokens n={res.tokens} />
      {res.retrieval === 'text' && ' · text fallback'}
    </div>
    {res.results.map((r) => {
      const o = other[r.id];
      const delta = o ? o - r.rank : null;
      return (
        <div key={r.id} className="cmp-row">
          <span className="rk sm">{r.rank}</span>
          <span className="ellipsis" style={{ flex: 1, minWidth: 0 }}>
            {truncate(r.stub, 70)}
          </span>
          {o === undefined ? (
            <span className="lbl blue">only {side}</span>
          ) : delta ? (
            <span className={`sm ${delta > 0 ? 'ok' : 'warn'}`}>{delta > 0 ? `↑${delta}` : `↓${-delta}`}</span>
          ) : (
            <span className="hint">=</span>
          )}
        </div>
      );
    })}
  </div>
);

/** Run the form (A) and a variant (B) on the same page and see which memories move. */
export const CompareCard: React.FC<{
  a: SearchForm;
  b: SearchForm;
  setB: (f: SearchForm) => void;
  resA: SearchResponse;
  resB: SearchResponse | null;
  running: boolean;
  onRun: () => void;
  onClose: () => void;
}> = ({ a, b, setB, resA, resB, running, onRun, onClose }) => {
  const set = <K extends keyof SearchForm>(k: K, v: SearchForm[K]) => setB({ ...b, [k]: v });
  const rankA = Object.fromEntries(resA.results.map((r) => [r.id, r.rank]));
  const rankB = resB ? Object.fromEntries(resB.results.map((r) => [r.id, r.rank])) : {};
  const diffs = COMPARED.filter(([k]) => !sameValue(a[k], b[k])).map(([, label]) => label);
  return (
    <div className="card">
      <div className="ch">
        <h2 data-h="3">Compare settings</h2>
        <span style={{ display: 'flex', gap: 8 }}>
          <button type="button" className="btn bp sm" disabled={running} onClick={onRun}>
            {running ? 'Running…' : 'Run A and B'}
          </button>
          <button type="button" className="btn bl sm" onClick={onClose}>
            Close
          </button>
        </span>
      </div>
      <p className="hint" style={{ margin: '0 0 10px' }}>
        A is the form on the left. Change B here, then run both.
      </p>
      <div className="cmp-form">
        <div className="f">
          <label htmlFor="bq">B · query</label>
          <input id="bq" className="in" value={b.query} onChange={(e) => set('query', e.target.value)} />
        </div>
        <div className="f">
          <label htmlFor="bmr">B · max results</label>
          <input id="bmr" className="in" type="number" min={1} max={SEARCH_MAX_RESULTS} value={b.max_results} onChange={(e) => set('max_results', Math.max(1, Number(e.target.value) || 10))} />
        </div>
        <div className="f">
          <label htmlFor="bwt">B · weight threshold · {b.weight_threshold.toFixed(2)}</label>
          <input id="bwt" type="range" min={0} max={100} value={Math.round(b.weight_threshold * 100)} onChange={(e) => set('weight_threshold', Number(e.target.value) / 100)} />
        </div>
        <div className="f">
          <label htmlFor="btk">B · max tokens</label>
          <input id="btk" className="in" type="number" min={0} value={b.max_response_tokens} onChange={(e) => set('max_response_tokens', Math.max(0, Number(e.target.value) || 0))} />
        </div>
        <label className="swrow">
          <span>B · rerank</span>
          <input type="checkbox" checked={b.rerank} onChange={(e) => set('rerank', e.target.checked)} />
        </label>
        <label className="swrow">
          <span>B · keyword signal</span>
          <input
            type="checkbox"
            checked={!b.disabled_signals.includes('keyword')}
            onChange={(e) => set('disabled_signals', e.target.checked ? b.disabled_signals.filter((x) => x !== 'keyword') : [...b.disabled_signals, 'keyword'])}
          />
        </label>
        <label className="swrow">
          <span>B · current versions only</span>
          <input type="checkbox" checked={b.current_only} onChange={(e) => set('current_only', e.target.checked)} />
        </label>
      </div>
      {diffs.length > 0 && (
        <p className="sm" style={{ margin: '10px 0 0' }}>
          Differs in: <b>{diffs.join(', ')}</b>
        </p>
      )}
      {resB ? (
        <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap', marginTop: 14 }}>
          <Column res={resA} other={rankB} side="A" />
          <Column res={resB} other={rankA} side="B" />
        </div>
      ) : (
        <p className="sm muted" style={{ marginTop: 12 }}>
          Run both to see which memories move up, drop out or appear.
        </p>
      )}
    </div>
  );
};
