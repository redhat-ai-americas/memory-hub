import React, { useState } from 'react';
import { accountsApi } from '@/api/accounts';
import { errorMessage } from '@/utils/format';
import type { HashRoute } from '@/hooks/useHashRoute';

/** SSO-authenticated invitation acceptance before a dashboard role exists. */
const InviteAccept: React.FC<{ route: HashRoute }> = ({ route }) => {
  const code = route.params.get('code') ?? '';
  const [busy, setBusy] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const accept = async () => {
    setBusy(true);
    setError(null);
    try {
      await accountsApi.acceptInvite(code);
      setAccepted(true);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };
  return <main className="body"><section className="card" style={{ maxWidth: 560, margin: '48px auto' }}>
    <h1>Accept MemoryHub invitation</h1>
    <p>Sign in through OpenShift with the SSO username named in the invitation. The link grants dashboard user access only to that person.</p>
    {!code ? <p role="alert">This invitation link has no code.</p> : accepted ? <>
      <p role="status">Access granted. Open the dashboard to continue.</p>
      <a className="btn bp" href="#/overview">Open dashboard</a>
    </> : <>
      {error && <p role="alert">{error}</p>}
      <button className="btn bp" type="button" disabled={busy} onClick={() => void accept()}>
        {busy ? 'Accepting…' : 'Accept invitation'}
      </button>
    </>}
  </section></main>;
};

export default InviteAccept;
