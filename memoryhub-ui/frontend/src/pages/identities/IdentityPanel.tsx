import React, { useState } from 'react';
import { identitiesApi } from '@/api/identities';
import { useApp } from '@/components/Shell';
import { ErrorState, SkLines, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { IdentityDetail, IdentityView } from '@/types/identities';
import { avatarColor, errorMessage, fmtDateTime, fmtInt, initials } from '@/utils/format';
import { ConfirmModal } from '../common';
import { ApiKeys } from './ApiKeys';
import { RoleGrants } from './RoleGrants';
import { lastUsedText, ownerText, PRIVATE_ACTIVITY, Spark, StatusLabel, TYPE_LABEL } from './shared';

/** One identity: owner binding, the last 24 hours of activity where visible, and its API keys. */
export const IdentityPanel: React.FC<{ row: IdentityView; onClose: () => void; onChanged: () => void }> = ({ row, onClose, onChanged }) => {
  const { role } = useApp();
  const { data, error, loading, reload } = useApi<IdentityDetail>(() => identitiesApi.identity(row.client_id), [row.client_id]);
  const identity: IdentityView = data ?? row;
  const name = identity.name || identity.client_id;
  return (
    <>
      <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
        <span className="idav" style={{ background: avatarColor(identity.client_id), width: 44, height: 44, fontSize: 14 }}>
          {initials(name)}
        </span>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h2 data-h="3" style={{ fontSize: 18 }}>
            {name}
          </h2>
          <div className="mono sm muted">{identity.client_id}</div>
        </div>
        <button type="button" className="btn bl" aria-label="Close details" onClick={onClose}>
          ✕
        </button>
      </div>
      {error && !data ? (
        <ErrorState error={error} onRetry={reload} compact />
      ) : loading && !data ? (
        <SkLines lines={8} />
      ) : (
        data && (
          <>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
              <span className={`lbl id-type-${data.identity_type}`}>{TYPE_LABEL[data.identity_type]}</span>
              <StatusLabel identity={data} role={role} />
            </div>
            <dl className="id-facts">
              <dt>Created</dt>
              <dd>{data.created_at ? fmtDateTime(data.created_at) : '—'}</dd>
              <dt>Last used</dt>
              <dd>{lastUsedText(data, role)}</dd>
              <dt>Scopes</dt>
              <dd style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                {data.scopes.length ? data.scopes.map((s) => <span className="code" key={s}>{s}</span>) : <span className="muted">none</span>}
              </dd>
            </dl>
            <section aria-label="Last 24 hours">
              <b className="sm">Last 24 h</b>
              {data.activity_24h ? (
                <>
                  <div className="id-activity">
                    <div>
                      <div className="muted">Searches</div>
                      <div className="num-lg">{fmtInt(data.activity_24h.searches)}</div>
                    </div>
                    <div>
                      <div className="muted">Writes</div>
                      <div className="num-lg">{fmtInt(data.activity_24h.writes)}</div>
                    </div>
                    <div>
                      <div className="muted">Denied</div>
                      <div className={`num-lg ${data.activity_24h.denied ? 'err' : ''}`}>{fmtInt(data.activity_24h.denied)}</div>
                    </div>
                  </div>
                  <Spark hourly={data.activity_24h.hourly} />
                </>
              ) : (
                <p className="sm muted" style={{ margin: '6px 0 0' }}>
                  {PRIVATE_ACTIVITY}
                </p>
              )}
            </section>
            <OwnerSection
              identity={data}
              canManage={role === 'admin'}
              onSaved={() => {
                reload();
                onChanged();
              }}
            />
            <RoleGrants clientId={data.client_id} canManage={role === 'admin'} />
            <ApiKeys identity={data} onChanged={onChanged} />
          </>
        )
      )}
    </>
  );
};

/**
 * Who the agent belongs to. The owner's name stays in the auth service, so
 * the panel says only whether it is bound and whether it is the viewer. An
 * Admin assigns, changes or clears the owner by username.
 */
const OwnerSection: React.FC<{ identity: IdentityView; canManage: boolean; onSaved: () => void }> = ({ identity, canManage, onSaved }) => {
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [owner, setOwner] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);
  const save = async () => {
    setBusy(true);
    setErr(null);
    try {
      await identitiesApi.setIdentityOwner(identity.client_id, owner.trim());
      toast(`${identity.client_id} now belongs to ${owner.trim()}.`);
      setEditing(false);
      setOwner('');
      onSaved();
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section aria-label="Owner">
      <b className="sm">Belongs to</b>
      <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 6, flexWrap: 'wrap' }}>
        <span className={`sm ${identity.bound ? '' : 'muted'}`} data-testid="owner-state">
          {ownerText(identity)}
        </span>
        {canManage && !editing && (
          <>
            <button type="button" className="btn bl sm" onClick={() => setEditing(true)}>
              {identity.bound ? 'Change owner' : 'Assign owner'}
            </button>
            {identity.bound && (
              <button type="button" className="btn bl sm" onClick={() => setClearing(true)}>
                Clear owner
              </button>
            )}
          </>
        )}
      </div>
      {editing && (
        <form
          style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 8, flexWrap: 'wrap' }}
          onSubmit={(e) => {
            e.preventDefault();
            if (owner.trim()) void save();
          }}
        >
          <label className="vh" htmlFor="id-owner">
            Owner username
          </label>
          <input id="id-owner" className="in" style={{ flex: '1 1 160px' }} value={owner} onChange={(e) => setOwner(e.target.value)} placeholder="OpenShift username" autoComplete="off" />
          <button type="submit" className="btn bp sm" disabled={busy || !owner.trim()}>
            Save owner
          </button>
          <button
            type="button"
            className="btn bl sm"
            onClick={() => {
              setEditing(false);
              setErr(null);
            }}
          >
            Cancel
          </button>
        </form>
      )}
      {err && (
        <div className="alert err-a" role="alert" style={{ marginTop: 8 }}>
          {err}
        </div>
      )}
      <p className="hint" style={{ margin: '6px 0 0' }}>
        {canManage
          ? 'The owner sees this agent’s memories as their own and manages its API keys. Owner names stay in the auth service and are not listed here.'
          : identity.owned
            ? 'You see this agent’s memories as your own and manage its API keys.'
            : 'The owner sees this agent’s memories as their own and manages its API keys.'}
      </p>
      {clearing && (
        <ConfirmModal
          title="Clear the owner?"
          confirmLabel="Clear owner"
          danger
          onClose={() => setClearing(false)}
          onConfirm={async () => {
            await identitiesApi.setIdentityOwner(identity.client_id, null);
            setClearing(false);
            toast(`Owner cleared for ${identity.client_id}.`);
            onSaved();
          }}
        >
          <p style={{ margin: 0 }}>
            <b>{identity.client_id}</b> will belong to no one. Its former owner loses access to its memories and API keys on their next request.
          </p>
        </ConfirmModal>
      )}
    </section>
  );
};
