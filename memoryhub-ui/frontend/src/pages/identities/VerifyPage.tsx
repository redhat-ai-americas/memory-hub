import React, { useState } from 'react';
import { connectApi } from '@/api/connect';
import { Empty, ErrorState, Icon, SkLines, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { CheckStatus, VerificationResult } from '@/types/connect';
import { errorMessage, fmtRelative } from '@/utils/format';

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
  return <div className="body"><div className="row-wrap">
    <div className="col-main">
      <div className="alert"><Icon.Info size={18} /><span className="sm">The dashboard checks the deployment, auth service and your current grants. Tool discovery and recall in a new session require a host-side check and are reported as not run.</span></div>
      <section className="card">
        <div className="ch"><h2 data-h="3">Connection check</h2>
          <button className="btn bp" type="button" onClick={run} disabled={busy || !data}>{busy ? 'Checking…' : data?.results.length ? 'Run again' : 'Run check'}</button></div>
        {error && !data ? <ErrorState error={error} onRetry={reload} /> : loading && !data ? <SkLines lines={5} /> : result ? <>
          <div className={`alert ${result.summary.fail ? 'err-a' : result.summary.warn ? 'warn-a' : 'ok-a'}`} role="status">
            <b>{result.summary.fail ? 'Something is broken' : result.summary.warn ? 'Works, with things to fix' : result.summary.not_run ? 'Partly checked' : 'Everything checked works'}</b>
            {' '}· {result.summary.pass} passed, {result.summary.warn} need attention, {result.summary.fail} failed, {result.summary.not_run} not run.
          </div>
          {result.checks.map((check) => <div className="side-item" key={check.id}>
            <b>{check.title}</b> <span className={`lbl ${check.status === 'pass' ? 'grn' : check.status === 'fail' ? 'red' : 'ylw'}`}>{LABEL[check.status]}</span>
            <div className="sm">{check.explanation}</div>
            {check.next_action && check.status !== 'pass' && <div className="hint">Next: {check.next_action}</div>}
          </div>)}
        </> : <Empty title="No check has run yet">Run a dashboard check to inspect the deployment and your access.</Empty>}
      </section>
    </div>
    <aside className="col-side">
      <section className="card"><h2 data-h="3">History</h2>
        {data?.results.length ? <ul className="vlist">{data.results.map((item) => <li key={item.id}>
          <button className={`vhist ${result?.id === item.id ? 'on' : ''}`} type="button" onClick={() => setSelected(item.id)} aria-pressed={result?.id === item.id}>
            <span><b className="sm">Dashboard</b><span className="hint" style={{ display: 'block' }}>{fmtRelative(item.created_at)}</span></span>
            <span className="sm">{item.summary.fail ? `${item.summary.fail} failed` : `${item.summary.pass} passed`}</span>
          </button>
        </li>)}</ul> : <p className="sm muted">Results you run appear here. The last 20 are kept.</p>}
      </section>
      <section className="card" aria-label="Next steps"><h2 data-h="3">Next steps</h2>
        {result ? nextSteps.length ? <ol>{nextSteps.map((step) => <li key={step.id}>
          <b>{step.title}</b><p className="sm muted">{step.action}</p>
        </li>)}</ol> : <p className="sm muted">Every check that ran passed. Host-side checks remain separate from the dashboard.</p>
          : <p className="sm muted">Connect an agent, then run a check to see what needs attention.</p>}
      </section>
    </aside>
  </div></div>;
};

export default VerifyPage;
