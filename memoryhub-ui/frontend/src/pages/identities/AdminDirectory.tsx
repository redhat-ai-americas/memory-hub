import React, { useState } from 'react';
import { buildHash } from '@/hooks/useHashRoute';
import type { IdentityView } from '@/types/identities';
import { Empty, ErrorState, Icon, SkTable } from '@/components/ui';
import { IdentityPanel } from './IdentityPanel';
import { lastUsedText, StatusLabel } from './shared';

type Account = {
  username: string;
  role: 'admin' | 'user' | null;
  status: 'active' | 'disabled' | 'not_signed_in';
};
type Role = { name: string; members: number; memories: number };
type Kind = 'all' | 'person' | 'user' | 'service';

export const AdminDirectory: React.FC<{
  clients: IdentityView[];
  accounts: Account[];
  roles: Role[];
  subjectRoles: Record<string, string[]>;
  serviceApiKeys: number | null;
  view: 'identities' | 'roles';
  selectedId: string | null;
  clientError: Error | null;
  accountError: Error | null;
  loading: boolean;
  onRetry: () => void;
  onSelect: (id: string | null) => void;
  onChanged: () => void;
}> = ({ clients, accounts, roles, subjectRoles, serviceApiKeys, view, selectedId, clientError, accountError, loading, onRetry, onSelect, onChanged }) => {
  const [kind, setKind] = useState<Kind>('all');
  const [query, setQuery] = useState('');
  const [role, setRole] = useState('');
  const [status, setStatus] = useState('');
  const needle = query.trim().toLowerCase();
  const rows = [
    ...accounts.map((account) => ({
      key: `person:${account.username}`, name: account.username, kind: 'person' as const,
      client: null as IdentityView | null,
      roles: [...(account.role === 'admin' ? ['Dashboard admin'] : []), ...(subjectRoles[account.username] ?? [])],
      status: account.status,
    })),
    ...clients.map((client) => ({
      key: client.client_id, name: client.name || client.client_id,
      kind: client.identity_type, client, roles: client.roles ?? [],
      status: client.status ?? 'not_visible',
    })),
  ];
  const shown = rows.filter((row) =>
    (kind === 'all' || row.kind === kind)
    && (!needle || `${row.name} ${row.client?.client_id ?? row.key}`.toLowerCase().includes(needle))
    && (!role || row.roles.includes(role))
    && (!status || row.status === status)
  );
  const selected = clients.find((client) => client.client_id === selectedId);
  const options = [...new Set([...roles.map((item) => item.name), 'Dashboard admin'])].sort();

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
      ) : <Empty compact title="No memory roles yet">Roles appear here when granted to an identity.</Empty>}
      <p className="hint">Counts include current, undeleted memories in this tenant's role scope.</p>
    </section>
  );

  if (view === 'roles') return <>
    {roleCard}
    <p className="hint">Open an agent in Identities to assign or revoke a memory role.</p>
  </>;

  return <>
    {(clientError || accountError) && <div className="alert" role="note">
      <Icon.Info size={16} />
      <span className="sm">{clientError ? 'The auth service did not answer; agent identities may be incomplete.' : 'The people directory is unavailable; people may be missing.'} No personal activity is shown to platform admins.</span>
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
        {options.map((name) => <option key={name} value={name}>{name}</option>)}
      </select>
      <label className="vh" htmlFor="admin-identity-status">Status</label>
      <select id="admin-identity-status" className="in" value={status} onChange={(event) => setStatus(event.target.value)}>
        <option value="">Status: any</option>
        {['active', 'new', 'stale', 'revoked', 'disabled', 'not_signed_in'].map((value) =>
          <option key={value} value={value}>{value.replace(/_/g, ' ')}</option>)}
      </select>
    </div>
    <section className="card id-directory-table" aria-label="Identities">
      {loading && !rows.length ? <SkTable rows={6} cols={7} /> : !rows.length && clientError && accountError ?
        <ErrorState error={clientError} onRetry={onRetry} /> : !shown.length ?
        <Empty title="No identities match">Clear a filter to see more.</Empty> :
        <div className="scroll"><table className="tbl mid">
          <thead><tr><th>Identity</th><th>Type</th><th>Acts for</th><th>Roles</th><th>Client</th><th>Last call</th><th>Status</th><th aria-label="Actions" /></tr></thead>
          <tbody>{shown.map((row) => <tr key={row.key} className={row.client ? 'clickable' : undefined} onClick={() => row.client && onSelect(row.client.client_id)} data-identity={row.client?.client_id} data-person={row.kind === 'person' ? row.name : undefined}>
            <td><b>{row.name}</b>{(row.client?.client_id ?? row.name) !== row.name && <div className="mono muted sm">{row.client?.client_id ?? row.name}</div>}</td>
            <td><span className={`lbl id-type-${row.kind}`}>{row.kind === 'person' ? 'user' : row.kind === 'user' ? 'user agent' : 'service'}</span></td>
            <td className="sm">{row.kind === 'person' ? '—' : row.client?.owned ? 'You' : row.client?.bound ? 'Bound to a person' : row.kind === 'service' ? 'tenant' : 'No owner'}</td>
            <td>{row.roles.length ? row.roles.map((name) => <span key={name} className="code id-directory-role">{name}</span>) : '—'}</td>
            <td className="mono sm">{row.client?.client_id ?? '—'}</td>
            <td className="sm">{row.client ? lastUsedText(row.client, 'admin') : 'Not visible'}</td>
            <td className="sm">{row.client ? <StatusLabel identity={row.client} role="admin" /> : row.status.replace(/_/g, ' ')}</td>
            <td onClick={(event) => event.stopPropagation()}>{row.client ? <button type="button" className="link-btn" onClick={() => onSelect(row.client!.client_id)}>{row.kind === 'service' ? 'Edit roles' : 'Details'}</button>
              : <a href={buildHash('/accounts')}>View account</a>}</td>
          </tr>)}</tbody>
        </table></div>}
    </section>
    {selected && <aside className="card id-panel" aria-label="Identity details" style={{ marginTop: 18 }}>
      <IdentityPanel key={selected.client_id} row={selected} onClose={() => onSelect(null)} onChanged={onChanged} />
    </aside>}
    <div className="acc-cards two id-directory-summary">
      <div style={{ flex: '1 1 360px', minWidth: 0 }}>{roleCard}</div>
      <section className="card" aria-label="Credentials behind these identities" style={{ flex: '1 1 360px', minWidth: 0 }}>
        <div className="id-directory-card-title"><h2 data-h="3">Credentials behind these identities</h2><a href={buildHash('/clients')}>OAuth clients &amp; keys</a></div>
        <dl className="id-facts">
          <dt>Service identities</dt><dd>{clients.filter((client) => client.identity_type === 'service').length}</dd>
          <dt>User agents</dt><dd>{clients.filter((client) => client.identity_type === 'user').length}</dd>
          <dt>Stale service identities</dt><dd>{clients.filter((client) => client.identity_type === 'service' && client.status === 'stale').length}</dd>
          <dt>OAuth clients</dt><dd>{clients.length}</dd>
          <dt>Service API keys</dt><dd>{serviceApiKeys ?? 'Unavailable'}</dd>
        </dl>
        <p className="hint">Personal agent keys are excluded. Manage keys and trusted issuers on the OAuth clients &amp; keys screen.</p>
      </section>
    </div>
    <div className="alert" role="note"><Icon.Info size={16} /><span className="sm">Seeing a user agent here never opens its owner's memory. Platform admins cannot see that person's activity or last call.</span></div>
  </>;
};
