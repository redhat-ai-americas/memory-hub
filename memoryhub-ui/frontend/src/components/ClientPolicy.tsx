import React, { useState } from 'react';
import { oauthPolicyApi } from '@/api/oauthPolicy';
import { Empty, ErrorState, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash } from '@/hooks/useHashRoute';
import { errorMessage } from '@/utils/format';
import type { TrustedIssuer } from '@/types/oauthPolicy';

/** The auth service enforces this policy; the editable values live in Tenant settings. */
export const ClientPolicyPanel: React.FC = () => {
  const { data, error, reload } = useApi(() => oauthPolicyApi.policy(), []);
  return <div className="body"><section className="card" aria-label="Client policy">
    <div className="ch"><h2 data-h="3">Client policy</h2><a className="sm" href={buildHash('/settings')}>Edit tenant settings</a></div>
    {error ? <ErrorState error={error} onRetry={reload} /> : !data ? <p>Loading policy…</p> : <>
      <dl>
        <dt>Connection methods</dt><dd>{data.connection_methods === 'oauth_keys' ? 'OAuth and API keys' : 'OAuth only'}</dd>
        <dt>Default key lifetime</dt><dd>{data.key_lifetime_days} days</dd>
        <dt>Maximum key lifetime</dt><dd>{data.key_lifetime_max_days} days</dd>
        <dt>Client creation</dt><dd>{data.can_create ? 'Allowed for your role' : 'Unavailable'}</dd>
      </dl>
      <h3>Assignable scopes</h3>
      <p className="sm muted">Scopes are checked again by the backend when a client is issued or changed.</p>
      {data.scopes.length ? <p className="mono sm">{data.scopes.join(' · ')}</p> : <Empty title="No assignable scopes" />}
    </>}
  </section></div>;
};

const IssuerRow: React.FC<{ row: TrustedIssuer; reload: () => void }> = ({ row, reload }) => {
  const toast = useToast();
  const [proof, setProof] = useState('');
  const [busy, setBusy] = useState(false);
  const act = async (action: () => Promise<unknown>, message: string) => {
    setBusy(true);
    try { await action(); toast(message); reload(); setProof(''); }
    catch (cause) { toast(errorMessage(cause), 'err'); }
    finally { setBusy(false); }
  };
  return <li className="card" style={{ marginBottom: 12 }}>
    <b>{row.issuer}</b> <span className={`lbl ${row.active ? 'grn' : 'ylw'}`}>{row.active ? 'Verified' : 'Pending proof'}</span>
    <p className="sm">Audience: <span className="mono">{row.audience}</span> · Keys: {row.key_ids.join(', ') || 'none'}</p>
    {row.active ? <button className="btn bs" disabled={busy} onClick={() => {
      if (window.confirm(`Disable ${row.issuer}?`)) void act(() => oauthPolicyApi.disableIssuer(row.id), 'Issuer disabled.');
    }}>Disable issuer</button> : <div className="f">
      <label htmlFor={`proof-${row.id}`}>Signed proof token</label>
      <textarea id={`proof-${row.id}`} className="in" value={proof} onChange={(e) => setProof(e.target.value)} placeholder="JWT signed by the pinned issuer key" />
      <button className="btn bp" disabled={!proof.trim() || busy} onClick={() => void act(() => oauthPolicyApi.verifyIssuer(row.id, proof.trim()), 'Issuer verified.')}>Verify ownership</button>
    </div>}
  </li>;
};

/** Issuers stay inactive until a valid signed proof is supplied. */
export const TrustedIssuersPanel: React.FC = () => {
  const toast = useToast();
  const { data, error, reload } = useApi(() => oauthPolicyApi.issuers(), []);
  const [issuer, setIssuer] = useState('');
  const [audience, setAudience] = useState('');
  const [jwks, setJwks] = useState('');
  const [busy, setBusy] = useState(false);
  const add = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    try {
      const parsed: unknown = JSON.parse(jwks);
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('JWKS must be a JSON object.');
      await oauthPolicyApi.addIssuer({ issuer: issuer.trim(), audience: audience.trim(), jwks: parsed });
      toast('Issuer registered. Verify ownership to activate it.');
      setIssuer(''); setAudience(''); setJwks(''); reload();
    } catch (cause) { toast(errorMessage(cause), 'err'); }
    finally { setBusy(false); }
  };
  return <div className="body">
    <section className="card" aria-label="Trusted issuers">
      <h2 data-h="3">Trusted issuers</h2>
      <p className="sm muted">Register a public RS256 key set, then prove ownership with a signed token. No private key is stored here.</p>
      {error ? <ErrorState error={error} onRetry={reload} /> : !data ? <p>Loading issuers…</p> : data.items.length ? <ul style={{ listStyle: 'none', padding: 0 }}>{data.items.map((row) => <IssuerRow key={row.id} row={row} reload={reload} />)}</ul> : <Empty title="No trusted issuers">Add one below to allow token exchange from another identity provider.</Empty>}
    </section>
    <section className="card" aria-label="Register issuer">
      <h2 data-h="3">Register issuer</h2>
      <form onSubmit={(event) => void add(event)} className="form-stack">
        <div className="f"><label htmlFor="issuer-url">Issuer URL</label><input id="issuer-url" className="in" type="url" required pattern="https://.*" value={issuer} onChange={(e) => setIssuer(e.target.value)} /></div>
        <div className="f"><label htmlFor="issuer-audience">Audience</label><input id="issuer-audience" className="in" required value={audience} onChange={(e) => setAudience(e.target.value)} /></div>
        <div className="f"><label htmlFor="issuer-jwks">Public JWKS JSON</label><textarea id="issuer-jwks" className="in mono" required rows={5} value={jwks} onChange={(e) => setJwks(e.target.value)} placeholder='{"keys":[{"kty":"RSA","kid":"...","n":"...","e":"AQAB"}]}' /></div>
        <button className="btn bp" type="submit" disabled={busy}>{busy ? 'Registering…' : 'Register issuer'}</button>
      </form>
    </section>
  </div>;
};
