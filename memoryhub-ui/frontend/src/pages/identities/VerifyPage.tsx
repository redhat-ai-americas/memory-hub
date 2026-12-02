import React, { useState } from 'react';
import { connectApi } from '@/api/connect';
import { ErrorState, SkLines, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { CheckStatus, VerificationResult } from '@/types/connect';
import { errorMessage, fmtDateTime } from '@/utils/format';

const LABEL: Record<CheckStatus, string> = { pass: 'Passed', warn: 'Needs attention', fail: 'Failed', not_run: 'Not run' };

const VerifyPage: React.FC = () => {
  const toast = useToast();
  const { data, error, loading, reload, setData } = useApi(connectApi.history, []);
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const result: VerificationResult | undefined = data?.results.find((item) => item.id === selected) ?? data?.results[0];
  const nextSteps = result?.checks.filter((check) => check.status !== 'pass').map((check) => ({
    id: check.id,
    title: check.title,
    action: check.next_action ?? (check.status === 'not_run' ? 'Run this check on the agent host; the dashboard cannot verify host tools or recall.' : check.explanation),
  })) ?? [];
  const run = async () => {
    setBusy(true);
    try {
      const next = await connectApi.run();
      if (data) setData({ ...data, results: [next, ...data.results].slice(0, 20) });
      setSelected(next.id);
      toast('Connection check finished.');
    } catch (e) {
      toast(errorMessage(e), 'err');
    } finally {
      setBusy(false);
    }
  };
  return <div className="body">
    <section className="card">
      <div className="ch"><h2 data-h="3">Connection check</h2>
        <button className="btn bp" type="button" onClick={run} disabled={busy || !data}>{busy ? 'Checking…' : 'Run check'}</button></div>
      <p className="sm muted">The dashboard checks deployment settings, auth service and your current grants. Tool discovery and recall require a check on the agent host and are shown as not run.</p>
      {error && !data ? <ErrorState error={error} onRetry={reload} /> : loading && !data ? <SkLines lines={5} /> : result ? <>
        <div className="alert" role="status">Result: <b>{result.summary.state}</b> · {result.summary.pass} passed, {result.summary.warn} need attention, {result.summary.fail} failed, {result.summary.not_run} not run.</div>
        {result.checks.map((check) => <div className="side-item" key={check.id}>
          <b>{check.title}</b> <span className={`lbl ${check.status === 'pass' ? 'grn' : check.status === 'fail' ? 'red' : 'ylw'}`}>{LABEL[check.status]}</span>
          <div className="sm">{check.explanation}</div>
          {check.next_action && check.status !== 'pass' && <div className="hint">Next: {check.next_action}</div>}
        </div>)}
      </> : <p>No check has run yet.</p>}
    </section>
    {result && <section className="card" aria-label="Next steps">
      <h2 data-h="3">Next steps</h2>
      {nextSteps.length ? <ol>{nextSteps.map((step) => <li key={step.id}>
        <b>{step.title}</b><p className="sm muted">{step.action}</p>
      </li>)}</ol> : <p className="sm muted">Every check that ran passed. Host-side checks remain separate from the dashboard.</p>}
    </section>}
    {data && data.results.length > 0 && <section className="card">
      <h2 data-h="3">History</h2>
      {data.results.map((item) => <button className="link-btn side-item" type="button" key={item.id}
        onClick={() => setSelected(item.id)} aria-pressed={result?.id === item.id}>
        {fmtDateTime(item.created_at)} · {item.summary.state} · {item.summary.pass} passed, {item.summary.not_run} not run
      </button>)}
    </section>}
  </div>;
};

export default VerifyPage;
