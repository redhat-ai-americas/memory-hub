import React from 'react';
import { Modal } from '@/components/ui';
import type { ExplainResult, SearchResponse } from '@/types/search';
import { MemoryPicker } from '../common';
import { FUNNEL_COLOR, STAGE_LABEL } from './model';
import { SignalBars } from './Results';

/** Where the candidates went: recall, retrieval cut, recheck, page, weight and budget. */
export const Funnel: React.FC<{ result: SearchResponse }> = ({ result }) => {
  const steps = result.funnel ?? [];
  const top = Math.max(1, ...steps.map((s) => s.count));
  return (
    <div className="card">
      <div className="ch">
        <h2 data-h="3">Why these results</h2>
        <span className="sm muted">
          {result.total_matching.toLocaleString()} matching · {result.candidates} ranked · {result.returned} on this page
        </span>
      </div>
      <div className="funnel">
        {steps.map((st) => (
          <div key={st.key} className="fstep">
            <span className="fl">{st.label}</span>
            <span className="fbar">
              <i style={{ width: `${Math.max(2, (st.count / top) * 100)}%`, background: FUNNEL_COLOR[st.key] ?? '#8a8d90' }} />
            </span>
            <span className="fn">
              <b>{st.count}</b>
              {st.dropped ? <span className="fd">−{st.dropped}</span> : null}
              {st.downgraded ? <span className="hint"> · {st.downgraded} as stub</span> : null}
            </span>
          </div>
        ))}
      </div>
      <p className="hint" style={{ margin: '10px 0 0' }}>
        Memories you cannot read are excluded before ranking and never counted here.
      </p>
    </div>
  );
};

/** "Why didn't X come back?": the stage where a picked memory stopped. */
export const WhyNot: React.FC<{
  items: ExplainResult[];
  open: boolean;
  setOpen: (o: boolean) => void;
  onAsk: (id: string) => void;
  onClear: () => void;
}> = ({ items, open, setOpen, onAsk, onClear }) => (
  <div className="card">
    <div className="ch">
      <h2 data-h="3">Why didn’t it come back?</h2>
      <span style={{ display: 'flex', gap: 8 }}>
        {items.length > 0 && (
          <button type="button" className="btn bl sm" onClick={onClear}>
            Clear
          </button>
        )}
        <button type="button" className="btn bs sm" onClick={() => setOpen(true)}>
          Pick a memory
        </button>
      </span>
    </div>
    {items.length === 0 ? (
      <p className="sm muted" style={{ margin: 0 }}>
        Pick a memory you expected. The search runs again and reports the stage where it stopped and how each signal ranked it.
      </p>
    ) : (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        {items.map((w) => (
          <div key={w.id} className={`why ${w.stage === 'returned' ? 'ok' : ''}`}>
            <span className={`lbl ${w.stage === 'returned' ? 'grn' : w.stage === 'missing' ? 'g' : 'org'}`}>{STAGE_LABEL[w.stage] ?? w.stage}</span>
            <div style={{ minWidth: 0, flex: 1 }}>
              <div className="sm b6 ellipsis">{w.stub ?? w.id}</div>
              <div className="sm muted">{w.detail}</div>
              {w.signals && <SignalBars signals={w.signals} label="Signals" />}
            </div>
          </div>
        ))}
      </div>
    )}
    {open && (
      <Modal title="Which memory did you expect?" onClose={() => setOpen(false)}>
        <MemoryPicker
          autoFocus
          onPick={(m) => {
            setOpen(false);
            onAsk(m.id);
          }}
        />
      </Modal>
    )}
  </div>
);
