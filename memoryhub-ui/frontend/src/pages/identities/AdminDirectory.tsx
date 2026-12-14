import React, { useState } from 'react';
import { identitiesApi } from '@/api/identities';
import { Empty, ErrorState, Icon, Modal, SkTable, useToast } from '@/components/ui';
import { buildHash } from '@/hooks/useHashRoute';
import type { AdminIdentityDirectoryRow, IdentityType } from '@/types/identities';
import { errorMessage, fmtRelative } from '@/utils/format';
import { ConfirmModal } from '../common';

type Role = { name: string; members: number; memories: number };
type Kind = 'all' | IdentityType;
type Row = {
  key: string;
  name: string;
  sublabel: string;
  kind: IdentityType;
  client: AdminIdentityDirectoryRow;
  roles: string[];
  status: string;
  lastCall: string | null;
  actsFor: string | null;
};

const statusName = (value: string) => value.replace(/_/g, ' ');

export const AdminDirectory: React.FC<{
  clients: AdminIdentityDirectoryRow[];
  roles: Role[];
  serviceApiKeys: number | null;
  view: 'identities' | 'roles';
  clientError: Error | null;
  loading: boolean;
  onRetry: () => void;
  onEditRoles: (kind: 'person' | 'client', subjectId: string) => void;
  onChanged: () => void;
}> = ({ clients, roles, serviceApiKeys, view, clientError, loading, onRetry, onEditRoles, onChanged }) => {
  const toast = useToast();
  const [kind, setKind] = useState<Kind>('all');
  const [query, setQuery] = useState('');
  const [role, setRole] = useState('');
  const [status, setStatus] = useState('');
  const [linkClient, setLinkClient] = useState<AdminIdentityDirectoryRow | null>(null);
  const [ownerId, setOwnerId] = useState('');
  const [linkError, setLinkError] = useState<string | null>(null);
  const [statusChange, setStatusChange] = useState<AdminIdentityDirectoryRow | null>(null);
  const [busy, setBusy] = useState(false);
  const needle = query.trim().toLowerCase();
  const rows: Row[] = clients.map((client) => ({
    key: client.client_id,
    name: client.name || client.client_id,
    sublabel: client.client_id,
    kind: client.identity_type,
    client,
    roles: client.roles ?? [],
    status: client.status ?? 'unknown',
    lastCall: client.last_call ?? null,
    actsFor: client.acts_for ?? (client.identity_type === 'service' ? 'tenant' : null),
  }));
  const shown = rows.filter((row) =>
    (kind === 'all' || row.kind === kind)
    && (!needle || `${row.name} ${row.sublabel}`.toLowerCase().includes(needle))
    && (!role || row.roles.includes(role))
    && (!status || row.status === status)
  );
  const roleOptions = [...new Set(roles.map((item) => item.name))].sort();
  const availableStatuses = [...new Set(rows.map((row) => row.status))].sort();

  const roleCard = (
    <section className="card" aria-label="Memory roles">
      <div className="id-directory-card-title">
        <h2 data-h="3">Roles</h2>
        <a href={buildHash('/memories', { scope: 'role' })}>Role memories</a>
      </div>
      {roles.length ? (
        <div className="scroll"><table className="tbl">
          <thead><tr><th>Role</th><th>Members</th><th>Role-scope memories</th></tr></thead>
          <tbody>{roles.map((item) => <tr key={item.name}>
            <td><span className="code">{item.name}</span></td>
            <td>{item.members}</td>
            <td>{item.memories}</td>
          </tr>)}</tbody>
        </table></div>
      ) : <Empty compact title="No memory roles yet">Assign a role to create its first grant.</Empty>}
      <p className="hint">A role is a tenant memory scope. Its grants do not change dashboard or OpenShift permissions.</p>
    </section>
  );

  if (view === 'roles') return <>
    {roleCard}
    <p className="hint">Use Assign role to grant a role directly to a person or agent identity.</p>
  </>;

  const updateIdentityStatus = async (client: AdminIdentityDirectoryRow) => {
    setBusy(true);
    try {
      const reissuing = client.status === 'revoked';
      await identitiesApi.updateClient(client.client_id, { active: reissuing });
      toast(reissuing ? `${client.client_id} re-issued.` : `${client.client_id} revoked.`);
      setStatusChange(null);
      onChanged();
    } catch (cause) {
      toast(errorMessage(cause), 'err');
    } finally {
      setBusy(false);
    }
  };

  const linkAgent = async () => {
    const username = ownerId.trim();
    if (!linkClient || !username) return;
    setBusy(true);
    setLinkError(null);
    try {
      await identitiesApi.setIdentityOwner(linkClient.client_id, username);
      toast(`${linkClient.client_id} is now linked to ${username}.`);
      setLinkClient(null);
      setOwnerId('');
      onChanged();
    } catch (cause) {
      setLinkError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };

  return <>
    {clientError && <div className="alert" role="note">
      <Icon.Info size={16} />
      <span className="sm">The auth service did not answer; client identities may be incomplete. Personal memory is never shown here.</span>
    </div>}
    <div className="filters id-directory-filters">
      <div className="type-chips" role="group" aria-label="Identity type">
        {([['all', 'All'], ['user', 'User agents'], ['service', 'Service agents']] as const).map(([value, label]) => (
          <button key={value} type="button" className={kind === value ? 'on' : ''} aria-pressed={kind === value} onClick={() => setKind(value)}>{label}</button>
        ))}
      </div>
      <span className="in-icon"><Icon.Search size={15} />
        <label className="vh" htmlFor="admin-identity-search">Search identities</label>
        <input id="admin-identity-search" className="in" placeholder="Search name or ID" value={query} onChange={(event) => setQuery(event.target.value)} />
      </span>
      <label className="vh" htmlFor="admin-identity-role">Role</label>
      <select id="admin-identity-role" className="in" value={role} onChange={(event) => setRole(event.target.value)}>
        <option value="">Role: any</option>
        {roleOptions.map((name) => <option key={name} value={name}>{name}</option>)}
      </select>
      <label className="vh" htmlFor="admin-identity-status">Status</label>
      <select id="admin-identity-status" className="in" value={status} onChange={(event) => setStatus(event.target.value)}>
        <option value="">Status: any</option>
        {availableStatuses.map((value) => <option key={value} value={value}>{statusName(value)}</option>)}
      </select>
    </div>
    <section className="card id-directory-table" aria-label="Identities">
      {loading && !rows.length ? <SkTable rows={6} cols={6} /> : !rows.length && clientError ?
        <ErrorState error={clientError} onRetry={onRetry} /> : !shown.length ?
        <Empty title="No identities match">Clear a filter to see more.</Empty> :
        <div className="scroll"><table className="tbl mid">
          <thead><tr><th>Identity</th><th>Type</th><th>Acts for</th><th>Client</th><th>Last call</th><th aria-label="Actions" /></tr></thead>
          <tbody>{shown.map((row) => <tr key={row.key} data-identity={row.client.client_id}>
            <td><b>{row.name}</b><div className="mono muted sm">{row.sublabel}</div></td>
            <td><span className={`lbl id-type-${row.kind}`}>{row.kind === 'user' ? 'user agent' : 'service'}</span></td>
            <td className="sm">{row.actsFor || '—'}</td>
            <td className="mono sm">{row.client.client_id}</td>
            <td className="sm">{row.lastCall ? fmtRelative(row.lastCall) : 'Never'}</td>
            <td><div className="id-directory-actions">
              {row.kind === 'service' ? (
                row.client?.status === 'revoked'
                  ? <button type="button" className="link-btn" onClick={() => setStatusChange(row.client)}>Re-issue</button>
                  : <button type="button" className="link-btn" onClick={() => onEditRoles('client', row.client.client_id)}>Edit roles</button>
              ) : (
                <>
                  {!row.client.acts_for && row.client.status !== 'revoked' && <button type="button" className="link-btn" onClick={() => { setLinkClient(row.client); setOwnerId(''); setLinkError(null); }}>Link owner</button>}
                  {row.client.status === 'revoked'
                    ? <button type="button" className="link-btn" onClick={() => setStatusChange(row.client)}>Re-issue</button>
                    : <button type="button" className="link-btn" onClick={() => setStatusChange(row.client)}>Revoke</button>}
                </>
              )}
            </div></td>
          </tr>)}</tbody>
        </table></div>}
    </section>
    <div className="acc-cards two id-directory-summary">
      <div style={{ flex: '1 1 360px', minWidth: 0 }}>{roleCard}</div>
      <section className="card" aria-label="Credentials behind these identities" style={{ flex: '1 1 360px', minWidth: 0 }}>
        <div className="id-directory-card-title"><h2 data-h="3">Credentials behind these identities</h2><a href={buildHash('/clients')}>OAuth clients &amp; keys</a></div>
        <dl className="id-facts">
          <dt>Service identities</dt><dd>{clients.filter((client) => client.identity_type === 'service').length}</dd>
          <dt>User agents</dt><dd>{clients.filter((client) => client.identity_type === 'user').length}</dd>
          <dt>Inactive identities</dt><dd>{clients.filter((client) => client.status === 'revoked').length}</dd>
          <dt>Stale identities</dt><dd>{clients.filter((client) => client.status === 'stale').length}</dd>
          <dt>OAuth clients</dt><dd>{clients.length}</dd>
          <dt>Service API keys</dt><dd>{serviceApiKeys ?? 'Unavailable'}</dd>
        </dl>
        <p className="hint">Only tenant service-key totals are shown. Personal keys and key activity stay private.</p>
      </section>
    </div>
    <div className="alert" role="note"><Icon.Info size={16} /><span className="sm">This directory shows agent identities and their operational metadata. User profiles are managed under Users &amp; access.</span></div>
    {linkClient && <Modal title={`Link ${linkClient.name || linkClient.client_id} to a user`} onClose={() => { setLinkClient(null); setLinkError(null); }} actions={<>
      <button type="button" className="btn bp" disabled={busy || !ownerId.trim()} onClick={() => void linkAgent()}>{busy ? 'Linking…' : 'Link owner'}</button>
      <button type="button" className="btn bg" onClick={() => { setLinkClient(null); setLinkError(null); }}>Cancel</button>
    </>}>
      <p className="hint">Enter the person's SSO username. User profiles are managed under Users &amp; access.</p>
      <div className="f"><label htmlFor="link-agent-owner">SSO username</label><input id="link-agent-owner" className="in" value={ownerId} onChange={(event) => setOwnerId(event.target.value)} /></div>
      {linkError && <p className="sm err" role="alert">{linkError}</p>}
    </Modal>}
    {statusChange && <ConfirmModal
      title={statusChange.status === 'revoked' ? 'Re-issue identity?' : 'Revoke identity?'}
      confirmLabel={statusChange.status === 'revoked' ? 'Re-issue' : 'Revoke'}
      danger={statusChange.status !== 'revoked'}
      onClose={() => setStatusChange(null)}
      onConfirm={() => updateIdentityStatus(statusChange)}
    >
      <p>{statusChange.status === 'revoked' ? 'This OAuth identity will become active again.' : 'This OAuth identity will no longer be able to call MemoryHub.'}</p>
    </ConfirmModal>}
  </>;
};
