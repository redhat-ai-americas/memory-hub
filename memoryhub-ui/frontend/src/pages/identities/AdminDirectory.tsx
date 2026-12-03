import React, { useState } from 'react';
import { identitiesApi } from '@/api/identities';
import { Empty, ErrorState, Icon, Modal, SkTable, useToast } from '@/components/ui';
import { buildHash } from '@/hooks/useHashRoute';
import type { AdminIdentityDirectoryRow, IdentityDirectoryPerson } from '@/types/identities';
import { errorMessage, fmtRelative } from '@/utils/format';
import { ConfirmModal } from '../common';

type Role = { name: string; members: number; memories: number };
type Kind = 'all' | 'person' | 'user' | 'service';
type Row = {
  key: string;
  name: string;
  sublabel: string;
  kind: Exclude<Kind, 'all'>;
  subjectId: string;
  client: AdminIdentityDirectoryRow | null;
  roles: string[];
  status: string;
  lastCall: string | null;
  actsFor: string | null;
};

const statusName = (value: string) => value.replace(/_/g, ' ');
const statusClass = (value: string) => value === 'active' ? 'id-active'
  : value === 'new' ? 'id-new'
    : value === 'stale' || value === 'not_signed_in' ? 'id-stale' : 'id-revoked';

export const AdminDirectory: React.FC<{
  clients: AdminIdentityDirectoryRow[];
  accounts: IdentityDirectoryPerson[];
  roles: Role[];
  subjectRoles: Record<string, string[]>;
  serviceApiKeys: number | null;
  view: 'identities' | 'roles';
  clientError: Error | null;
  accountError: Error | null;
  loading: boolean;
  onRetry: () => void;
  onEditRoles: (kind: 'person' | 'client', subjectId: string) => void;
  onChanged: () => void;
}> = ({ clients, accounts, roles, subjectRoles, serviceApiKeys, view, clientError, accountError, loading, onRetry, onEditRoles, onChanged }) => {
  const toast = useToast();
  const [kind, setKind] = useState<Kind>('all');
  const [query, setQuery] = useState('');
  const [role, setRole] = useState('');
  const [status, setStatus] = useState('');
  const [linkPerson, setLinkPerson] = useState<string | null>(null);
  const [agentId, setAgentId] = useState('');
  const [statusChange, setStatusChange] = useState<AdminIdentityDirectoryRow | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const needle = query.trim().toLowerCase();
  const rows: Row[] = [
    ...accounts.map((account) => ({
      key: `person:${account.username}`,
      name: account.display_name || account.username,
      sublabel: account.username,
      kind: 'person' as const,
      subjectId: account.username,
      client: null,
      roles: subjectRoles[account.username] ?? [],
      status: account.status,
      lastCall: account.last_call,
      actsFor: null,
    })),
    ...clients.map((client) => ({
      key: client.client_id,
      name: client.name || client.client_id,
      sublabel: client.client_id,
      kind: client.identity_type,
      subjectId: client.client_id,
      client,
      roles: client.roles ?? [],
      status: client.status ?? 'unknown',
      lastCall: client.last_call ?? null,
      actsFor: client.acts_for ?? (client.identity_type === 'service' ? 'tenant' : null),
    })),
  ];
  const shown = rows.filter((row) =>
    (kind === 'all' || row.kind === kind)
    && (!needle || `${row.name} ${row.sublabel}`.toLowerCase().includes(needle))
    && (!role || row.roles.includes(role))
    && (!status || row.status === status)
  );
  const roleOptions = [...new Set(roles.map((item) => item.name))].sort();
  const availableStatuses = [...new Set(rows.map((row) => row.status))].sort();
  const unownedUserAgents = clients.filter((client) => client.identity_type === 'user' && !client.acts_for);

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
    setActionError(null);
    try {
      const reissuing = client.status === 'revoked';
      await identitiesApi.updateClient(client.client_id, { active: reissuing });
      toast(reissuing ? `${client.client_id} re-issued.` : `${client.client_id} revoked.`);
      setStatusChange(null);
      onChanged();
    } catch (cause) {
      setActionError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };

  const linkAgent = async () => {
    if (!linkPerson || !agentId) return;
    setBusy(true);
    setActionError(null);
    try {
      await identitiesApi.setIdentityOwner(agentId, linkPerson);
      toast(`${agentId} is now linked to ${linkPerson}.`);
      setLinkPerson(null);
      setAgentId('');
      onChanged();
    } catch (cause) {
      setActionError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };

  return <>
    {(clientError || accountError) && <div className="alert" role="note">
      <Icon.Info size={16} />
      <span className="sm">{clientError ? 'The auth service did not answer; client identities may be incomplete.' : 'The people directory is unavailable; people may be missing.'} Personal memory is never shown here.</span>
    </div>}
    <div className="filters id-directory-filters">
      <div className="type-chips" role="group" aria-label="Identity type">
        {([['all', 'All'], ['person', 'Users'], ['user', 'User agents'], ['service', 'Service agents']] as const).map(([value, label]) => (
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
      {loading && !rows.length ? <SkTable rows={6} cols={8} /> : !rows.length && clientError && accountError ?
        <ErrorState error={clientError} onRetry={onRetry} /> : !shown.length ?
        <Empty title="No identities match">Clear a filter to see more.</Empty> :
        <div className="scroll"><table className="tbl mid">
          <thead><tr><th>Identity</th><th>Type</th><th>Acts for</th><th>Roles</th><th>Client</th><th>Last call</th><th>Status</th><th aria-label="Actions" /></tr></thead>
          <tbody>{shown.map((row) => <tr key={row.key} data-identity={row.client?.client_id} data-person={row.kind === 'person' ? row.subjectId : undefined}>
            <td><b>{row.name}</b><div className="mono muted sm">{row.sublabel}</div></td>
            <td><span className={`lbl id-type-${row.kind}`}>{row.kind === 'person' ? 'user' : row.kind === 'user' ? 'user agent' : 'service'}</span></td>
            <td className="sm">{row.actsFor || '—'}</td>
            <td>{row.roles.length ? row.roles.map((name) => <span key={name} className="code id-directory-role">{name}</span>) : '—'}</td>
            <td className="mono sm">{row.client?.client_id ?? '—'}</td>
            <td className="sm">{row.lastCall ? fmtRelative(row.lastCall) : 'Never'}</td>
            <td><span className={`lbl id-st ${statusClass(row.status)}`}>{statusName(row.status)}</span></td>
            <td>
              {row.kind === 'person' ? <button type="button" className="link-btn" onClick={() => {
                setLinkPerson(row.subjectId);
                setAgentId('');
                setActionError(null);
              }}>Link agent</button> : row.kind === 'service' ? (
                row.client?.status === 'revoked'
                  ? <button type="button" className="link-btn" onClick={() => setStatusChange(row.client)}>Re-issue</button>
                  : <button type="button" className="link-btn" onClick={() => onEditRoles('client', row.subjectId)}>Edit roles</button>
              ) : (
                row.client?.status === 'revoked'
                  ? <button type="button" className="link-btn" onClick={() => setStatusChange(row.client)}>Re-issue</button>
                  : <button type="button" className="link-btn" onClick={() => setStatusChange(row.client)}>Revoke</button>
              )}
            </td>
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
    <div className="alert" role="note"><Icon.Info size={16} /><span className="sm">Admins can see identity status, last call and who an agent acts for. This directory never grants access to personal memories or detailed user activity.</span></div>

    {linkPerson && <Modal title={`Link an agent to ${linkPerson}`} onClose={() => setLinkPerson(null)}>
      <p className="hint">Only an unowned user agent can be linked here. Ownership gives that person access to the agent's memories and credentials.</p>
      {unownedUserAgents.length ? <div className="f">
        <label htmlFor="link-agent-client">User agent</label>
        <select id="link-agent-client" className="in" value={agentId} onChange={(event) => setAgentId(event.target.value)}>
          <option value="">Choose an unowned user agent</option>
          {unownedUserAgents.map((client) => <option key={client.client_id} value={client.client_id}>{client.name || client.client_id} · {client.client_id}</option>)}
        </select>
      </div> : <Empty compact title="No unowned user agents">Create or register the agent first, then link it here.</Empty>}
      {actionError && <p className="sm err" role="alert">{actionError}</p>}
      <div className="modal-actions">
        <button type="button" className="btn bp" disabled={busy || !agentId} onClick={() => void linkAgent()}>{busy ? 'Linking…' : 'Link agent'}</button>
        <button type="button" className="btn bg" onClick={() => setLinkPerson(null)}>Cancel</button>
      </div>
    </Modal>}
    {statusChange && <ConfirmModal
      title={statusChange.status === 'revoked' ? 'Re-issue identity?' : 'Revoke identity?'}
      confirmLabel={statusChange.status === 'revoked' ? 'Re-issue' : 'Revoke'}
      danger={statusChange.status !== 'revoked'}
      onClose={() => { setStatusChange(null); setActionError(null); }}
      onConfirm={() => updateIdentityStatus(statusChange)}
    >
      <p>{statusChange.status === 'revoked' ? 'This OAuth identity will become active again.' : 'This OAuth identity will no longer be able to call MemoryHub.'}</p>
    </ConfirmModal>}
  </>;
};
