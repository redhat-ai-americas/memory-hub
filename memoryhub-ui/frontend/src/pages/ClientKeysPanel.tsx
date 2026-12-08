import React, { useState } from 'react';
import { identitiesApi } from '@/api/identities';
import { useApp } from '@/components/Shell';
import { copyText, Empty, ErrorState, Modal, SkTable, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { ApiKey, ApiKeyCreated, ClientResponse } from '@/types/identities';
import { errorMessage, fmtRelative } from '@/utils/format';
import { ConfirmModal } from './common';

const stateOf = (key: ApiKey) => key.revoked_at ? 'Revoked' : key.expires_at && Date.parse(key.expires_at) <= Date.now() ? 'Expired' : 'Active';

/** Inspect one client's named keys. The auth service owns the keys and their secrets. */
export const ClientKeysPanel: React.FC<{ clients: ClientResponse[] }> = ({ clients }) => {
  const { role, me } = useApp();
  const toast = useToast();
  const [choice, setChoice] = useState('');
  const [serviceOffset, setServiceOffset] = useState(0);
  const serviceKeys = useApi(() => identitiesApi.serviceKeys(serviceOffset, 25), [serviceOffset]);
  const client = clients.find((item) => item.client_id === choice) ?? clients[0];
  const state = useApi(() => client ? identitiesApi.apiKeys(client.client_id) : Promise.resolve({ items: [] }), [client?.client_id]);
  const [issueOpen, setIssueOpen] = useState(false);
  const [label, setLabel] = useState('');
  const [expiry, setExpiry] = useState('90');
  const [created, setCreated] = useState<ApiKeyCreated | null>(null);
  const [revoking, setRevoking] = useState<ApiKey | null>(null);
  const [busy, setBusy] = useState(false);
  const privateAgent = role === 'admin' && client?.identity_type === 'user';
  const who = (name: string | null) => !name ? '' : name === me?.username ? ' by you' : privateAgent ? '' : ` by ${name}`;

  const issue = async () => {
    if (!client || !label.trim()) return;
    setBusy(true);
    try {
      const key = await identitiesApi.issueApiKey(client.client_id, { label: label.trim(), ...(expiry ? { expires_in_days: Number(expiry) } : {}) });
      setCreated(key);
      setIssueOpen(false);
      setLabel('');
      state.reload();
      serviceKeys.reload();
    } catch (cause) { toast(errorMessage(cause), 'err'); }
    finally { setBusy(false); }
  };

  return <div className="body">
    <div className="filters">
      <label htmlFor="key-client">Client</label>
      <select id="key-client" className="in auto" value={client?.client_id ?? ''} onChange={(event) => { setChoice(event.target.value); setCreated(null); }}>
        {clients.map((item) => <option key={item.client_id} value={item.client_id}>{item.client_name} · {item.client_id}</option>)}
      </select>
      <button type="button" className="btn bp" disabled={!client?.owned || !client.active} onClick={() => setIssueOpen(true)}>New API key</button>
    </div>
    {privateAgent && <div className="alert" role="note">The owner’s activity is private. Key usage and other people’s names are hidden.</div>}
    {created && <div className="card" role="status">
      <div className="ch"><h2 data-h="3">API key issued · {created.label}</h2><button type="button" className="btn bl" onClick={() => setCreated(null)}>Dismiss</button></div>
      <p className="sm">Copy this key now. It is shown once.</p>
      <div className="secret"><code style={{ flex: 1, overflowWrap: 'anywhere' }}>{created.api_key}</code>
        <button type="button" className="btn bl sm" onClick={() => void copyText(created.api_key).then((ok) => toast(ok ? 'API key copied.' : 'Copy failed.', ok ? 'ok' : 'err'))}>Copy</button></div>
    </div>}
    <section className="card" aria-label="Tenant service API keys">
      <div className="ch"><h2 data-h="3">Service API keys across the tenant</h2><span className="sm muted">{serviceKeys.data?.total ?? '—'} total</span></div>
      {serviceKeys.error && !serviceKeys.data ? <ErrorState error={serviceKeys.error} onRetry={serviceKeys.reload} />
        : serviceKeys.loading && !serviceKeys.data ? <SkTable rows={3} cols={4} />
          : !serviceKeys.data?.items.length ? <Empty compact title="No service API keys">Service keys appear here when issued.</Empty>
            : <div className="scroll"><table className="tbl mid"><thead><tr>
              <th>Key</th><th>Service client</th><th>Last used</th><th>Status</th>
            </tr></thead><tbody>{serviceKeys.data.items.map((key) => <tr key={key.id}>
              <td><b>{key.label}</b><div className="mono sm muted">{key.prefix}…</div></td>
              <td><button type="button" className="link-btn" onClick={() => setChoice(key.client_id)}>{key.client_name}</button></td>
              <td className="sm">{key.last_used_at ? fmtRelative(key.last_used_at) : 'Never'}</td>
              <td>{key.client_active ? stateOf(key) : 'Client inactive'}</td>
            </tr>)}</tbody></table></div>}
      <div className="filters">
        <button type="button" className="btn bg sm" disabled={serviceOffset === 0} onClick={() => setServiceOffset(Math.max(0, serviceOffset - 25))}>Previous</button>
        <button type="button" className="btn bg sm" disabled={!serviceKeys.data || serviceOffset + 25 >= serviceKeys.data.total} onClick={() => setServiceOffset(serviceOffset + 25)}>Next</button>
      </div>
    </section>
    <section className="card" aria-label="Named API keys">
      <div className="ch"><h2 data-h="3">API keys{client ? ` · ${client.client_name}` : ''}</h2></div>
      {!client ? <Empty title="No clients yet">Create a client before issuing a key.</Empty>
        : state.error && !state.data ? <ErrorState error={state.error} onRetry={state.reload} />
          : state.loading && !state.data ? <SkTable rows={3} cols={5} />
            : !state.data?.items.length ? <Empty title="No named API keys">Issue one key per machine or tool so it can be revoked separately.</Empty>
              : <div className="scroll"><table className="tbl mid"><thead><tr>
                <th>Key</th><th>Created</th><th>Expires</th><th>Last used</th><th>Status</th><th><span className="vh">Actions</span></th>
              </tr></thead><tbody>{state.data.items.map((key) => <tr key={key.id}>
                <td><b>{privateAgent ? 'User agent key' : key.label}</b><div className="mono sm muted">{key.prefix}…</div></td>
                <td className="sm">{fmtRelative(key.created_at)}{who(key.created_by)}</td>
                <td className="sm">{key.expires_at ? fmtRelative(key.expires_at) : 'Never'}</td>
                <td className="sm">{privateAgent ? 'Not visible' : key.last_used_at ? fmtRelative(key.last_used_at) : 'Never'}</td>
                <td><span className={`lbl ${stateOf(key) === 'Active' ? 'grn' : 'g'}`}>{stateOf(key)}</span></td>
                <td>{stateOf(key) === 'Active' && <button type="button" className="link-btn" onClick={() => setRevoking(key)}>Revoke</button>}</td>
              </tr>)}</tbody></table></div>}
    </section>
    {issueOpen && <Modal title={`New API key for ${client?.client_name ?? ''}`} onClose={() => setIssueOpen(false)} actions={<>
      <button type="button" className="btn bp" disabled={busy || !label.trim()} onClick={() => void issue()}>{busy ? 'Issuing…' : 'Issue key'}</button>
      <button type="button" className="btn bg" onClick={() => setIssueOpen(false)}>Cancel</button>
    </>}>
      <div className="f"><label htmlFor="key-label">Label</label><input id="key-label" className="in" maxLength={255} value={label} onChange={(event) => setLabel(event.target.value)} /></div>
      <div className="f"><label htmlFor="key-expiry">Expires</label><select id="key-expiry" className="in" value={expiry} onChange={(event) => setExpiry(event.target.value)}>
        <option value="30">30 days</option><option value="90">90 days</option><option value="365">1 year</option><option value="">Never</option>
      </select></div>
    </Modal>}
    {revoking && client && <ConfirmModal title="Revoke API key?" confirmLabel="Revoke key" danger onClose={() => setRevoking(null)}
      onConfirm={async () => { await identitiesApi.revokeApiKey(client.client_id, revoking.id); setRevoking(null); state.reload(); serviceKeys.reload(); toast('API key revoked.'); }}>
      <b>{revoking.label}</b> stops working for {client.client_name}. Other keys and OAuth credentials remain active.
    </ConfirmModal>}
  </div>;
};
