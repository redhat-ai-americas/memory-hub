import React, { useState } from 'react';
import { identitiesApi } from '@/api/identities';
import { useApp } from '@/components/Shell';
import { copyText, ErrorState, Modal, SkLines, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { ApiKey, ApiKeyCreated, IdentityView } from '@/types/identities';
import { errorMessage, fmtDateTime, fmtRelative } from '@/utils/format';
import { ConfirmModal } from '../common';
import { activityVisible } from './shared';

const EXPIRY_OPTIONS: { value: string; label: string }[] = [
  { value: '30', label: '30 days' },
  { value: '90', label: '90 days' },
  { value: '365', label: '1 year' },
  { value: '', label: 'Never' },
];

const keyState = (key: ApiKey, now = Date.now()): 'revoked' | 'expired' | 'active' => {
  if (key.revoked_at) return 'revoked';
  if (key.expires_at && new Date(key.expires_at).getTime() <= now) return 'expired';
  return 'active';
};

/**
 * Named API keys of one agent (GET/POST /api/clients/{id}/keys). Only the
 * agent's owner issues keys, and sees each one once. The owner revokes their
 * agent's keys; an Admin may revoke any client's key to protect the tenant.
 */
export const ApiKeys: React.FC<{ identity: IdentityView; onChanged?: () => void }> = ({ identity, onChanged }) => {
  const toast = useToast();
  const { role, me } = useApp();
  const { data, error, loading, reload } = useApi(() => identitiesApi.apiKeys(identity.client_id), [identity.client_id]);
  const [issuing, setIssuing] = useState(false);
  const [created, setCreated] = useState<ApiKeyCreated | null>(null);
  const [revoking, setRevoking] = useState<ApiKey | null>(null);
  const canIssue = identity.owned && identity.active;
  const canRevoke = identity.owned || role === 'admin';
  const visible = activityVisible(role, identity);
  const keys = data?.items ?? [];
  // Who issued or revoked a key names a person; for a user agent seen by an Admin that is
  // its owner, whose name stays private. The viewer always sees their own actions.
  const who = (name: string | null) => (!name ? '' : name === me?.username ? ' by you' : visible ? ` by ${name}` : '');

  return (
    <div className="id-keys">
      <div className="ch" style={{ marginBottom: 6 }}>
        <b className="sm">API keys</b>
        {canIssue && (
          <button type="button" className="btn bl sm" onClick={() => setIssuing(true)}>
            New API key
          </button>
        )}
      </div>
      {created && <NewKeyCard created={created} onDismiss={() => setCreated(null)} />}
      {error && !data ? (
        <ErrorState error={error} onRetry={reload} compact />
      ) : loading && !data ? (
        <SkLines lines={3} />
      ) : keys.length === 0 ? (
        <p className="sm muted" style={{ margin: 0 }}>
          {canIssue ? 'No named API keys yet. Issue one per machine or tool so you can revoke it alone.' : 'No named API keys.'}
        </p>
      ) : (
        <ul className="id-key-list" aria-label={`API keys of ${identity.client_id}`}>
          {keys.map((k) => {
            const state = keyState(k);
            return (
              <li key={k.id} data-key={k.id}>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontWeight: 600 }}>{k.label}</div>
                  <div className="sm muted">
                    <span className="mono">{k.prefix}…</span> · created {fmtRelative(k.created_at)}{who(k.created_by)}
                    {k.expires_at && state !== 'revoked' && <> · {state === 'expired' ? 'expired' : 'expires'} {fmtDateTime(k.expires_at)}</>}
                  </div>
                  <div className="sm muted">
                    {state === 'revoked'
                      ? `Revoked ${fmtRelative(k.revoked_at)}${who(k.revoked_by)}`
                      : !visible
                        ? 'Last use not visible'
                        : k.last_used_at
                          ? `Last used ${fmtRelative(k.last_used_at)}`
                          : 'Never used'}
                  </div>
                </div>
                {state === 'active' ? (
                  canRevoke && (
                    <button type="button" className="btn bl sm" aria-label={`Revoke ${k.label}`} onClick={() => setRevoking(k)}>
                      Revoke
                    </button>
                  )
                ) : (
                  state === 'expired' && <span className="lbl id-st id-stale">Expired</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {issuing && (
        <IssueKeyModal
          identity={identity}
          onClose={() => setIssuing(false)}
          onIssued={(key) => {
            setIssuing(false);
            setCreated(key);
            reload();
            onChanged?.();
          }}
        />
      )}
      {revoking && (
        <ConfirmModal
          title="Revoke API key?"
          confirmLabel="Revoke key"
          danger
          onClose={() => setRevoking(null)}
          onConfirm={async () => {
            await identitiesApi.revokeApiKey(identity.client_id, revoking.id);
            setRevoking(null);
            toast(`Key “${revoking.label}” revoked and removed.`);
            reload();
            onChanged?.();
          }}
        >
          <p style={{ margin: 0 }}>
            <b>{revoking.label}</b> (<span className="mono">{revoking.prefix}…</span>) stops working for <b>{identity.client_id}</b> and is removed from
            the key list. Its stored hash is deleted; the security audit event remains. Other keys and OAuth credentials keep working. Cached API-key
            validation may accept it for up to five minutes.
          </p>
        </ConfirmModal>
      )}
    </div>
  );
};

const IssueKeyModal: React.FC<{ identity: IdentityView; onClose: () => void; onIssued: (key: ApiKeyCreated) => void }> = ({ identity, onClose, onIssued }) => {
  const [label, setLabel] = useState('');
  const [expiry, setExpiry] = useState('90');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      onIssued(await identitiesApi.issueApiKey(identity.client_id, { label: label.trim(), ...(expiry ? { expires_in_days: Number(expiry) } : {}) }));
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      title={`New API key for ${identity.name ?? identity.client_id}`}
      onClose={onClose}
      actions={
        <>
          <button type="button" className="btn bp" disabled={busy || !label.trim()} onClick={submit}>
            {busy ? 'Issuing…' : 'Issue key'}
          </button>
          <button type="button" className="btn bg" onClick={onClose}>
            Cancel
          </button>
        </>
      }
    >
      <div className="f">
        <label htmlFor="key-label">Label</label>
        <input id="key-label" className="in" maxLength={255} placeholder="e.g. laptop, CI runner" value={label} onChange={(e) => setLabel(e.target.value)} />
        <span className="hint">Name the machine or tool that will use it, so you know which key to revoke.</span>
      </div>
      <div className="f">
        <label htmlFor="key-expiry">Expires</label>
        <select id="key-expiry" className="in" value={expiry} onChange={(e) => setExpiry(e.target.value)}>
          {EXPIRY_OPTIONS.map((o) => (
            <option key={o.value || 'never'} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      </div>
      {err && <div className="alert err-a">{err}</div>}
    </Modal>
  );
};

const NewKeyCard: React.FC<{ created: ApiKeyCreated; onDismiss: () => void }> = ({ created, onDismiss }) => {
  const toast = useToast();
  return (
    <div className="alert ok-a" role="status" style={{ flexDirection: 'column', gap: 8, marginBottom: 10 }}>
      <div style={{ display: 'flex', width: '100%', alignItems: 'center', gap: 8 }}>
        <b style={{ flex: 1 }}>Key “{created.label}” issued. Copy it now: it is shown once.</b>
        <button type="button" className="btn bl sm" aria-label="Dismiss" onClick={onDismiss}>
          ✕
        </button>
      </div>
      <div className="secret" style={{ width: '100%' }}>
        <span style={{ flex: 1 }} data-testid="new-api-key">
          {created.api_key}
        </span>
        <button
          type="button"
          className="btn bl sm"
          style={{ padding: '2px 6px' }}
          onClick={async () => toast((await copyText(created.api_key)) ? 'API key copied.' : 'Copy failed — select the text instead.')}
        >
          Copy
        </button>
      </div>
    </div>
  );
};
