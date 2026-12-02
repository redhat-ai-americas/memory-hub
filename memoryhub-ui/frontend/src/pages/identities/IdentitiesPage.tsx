import React, { useState } from 'react';
import { identitiesApi } from '@/api/identities';
import { PageHeader, Tabs, useApp } from '@/components/Shell';
import { Empty, ErrorState, Icon, Modal, Seg, SkLines, SkTable, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash, navigate, type HashRoute } from '@/hooks/useHashRoute';
import type { IdentityStatus, IdentityType } from '@/types/identities';
import { avatarColor, errorMessage, initials } from '@/utils/format';
import { CreateClientModal } from '../Clients';
import { IdentityPanel } from './IdentityPanel';
import { LinkAgentModal } from './LinkAgentModal';
import { activityVisible, lastUsedText, ownerText, PRIVATE_ACTIVITY, StatusLabel, TYPE_LABEL } from './shared';

const STATUSES: IdentityStatus[] = ['new', 'active', 'stale', 'revoked'];
const TYPES: IdentityType[] = ['user', 'service'];

const pick = <T extends string>(value: string | null, allowed: readonly T[]): T | '' => (allowed.includes(value as T) ? (value as T) : '');

/** The role directory is shared by the overview card and the Roles tab. */
const AdminRoleDirectory: React.FC<{ compact?: boolean }> = ({ compact = false }) => {
  const { data, error, loading, reload } = useApi(() => identitiesApi.roleScopes(), []);
  return (
    <section className="card" aria-label="Memory roles">
      <h2 data-h="3">Memory roles</h2>
      <p className="hint">Role scopes control access to role memories; dashboard access is managed in Users &amp; access.</p>
      {error ? <ErrorState error={error} onRetry={reload} compact /> : loading && !data ? <SkLines lines={3} /> : data?.items.length ? (
        <div className="scroll">
          <table className="tbl">
            <thead><tr><th>Role</th><th>Members</th></tr></thead>
            <tbody>{(data.roles ?? data.items.map((name) => ({ name, members: 0 }))).slice(0, compact ? 5 : undefined).map(({ name, members }) => (
              <tr key={name}><td><span className="code">{name}</span></td><td>{members}</td></tr>
            ))}</tbody>
          </table>
          {compact && data.items.length > 5 && <p className="hint">{data.items.length - 5} more roles in the Roles tab.</p>}
        </div>
      ) : <Empty compact title="No memory roles yet">Roles appear here when assigned to an identity.</Empty>}
    </section>
  );
};

const AssignRoleModal: React.FC<{ onClose: () => void; onAssigned: (clientId: string) => void }> = ({ onClose, onAssigned }) => {
  const { data: identities, error: identitiesError, loading: identitiesLoading, reload } = useApi(() => identitiesApi.identities({}), []);
  const { data: roles } = useApi(() => identitiesApi.roleScopes(), []);
  const [clientId, setClientId] = useState('');
  const [roleName, setRoleName] = useState('');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const assign = async () => {
    if (!clientId || !roleName.trim()) return;
    setBusy(true);
    setProblem(null);
    try {
      await identitiesApi.assignIdentityRole(clientId, roleName.trim());
      onAssigned(clientId);
    } catch (error) {
      setProblem(errorMessage(error));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="Assign memory role" onClose={onClose} actions={<>
      <button type="button" className="btn bs" onClick={onClose}>Cancel</button>
      <button type="button" className="btn bp" disabled={busy || !clientId || !roleName.trim()} onClick={() => void assign()}>Assign role</button>
    </>}>
      <p className="hint">Memory roles grant access to role-scoped memories. They do not grant dashboard administrator access.</p>
      {identitiesError ? <ErrorState error={identitiesError} onRetry={reload} compact /> : identitiesLoading && !identities ? <SkLines lines={2} /> : (
        <>
          <label htmlFor="assign-role-identity">Agent</label>
          <select id="assign-role-identity" className="in" value={clientId} onChange={(event) => setClientId(event.target.value)}>
            <option value="">Choose an agent</option>
            {identities?.items.map((identity) => <option key={identity.client_id} value={identity.client_id}>
              {identity.name || identity.client_id} ({identity.client_id})
            </option>)}
          </select>
          <label htmlFor="assign-role-name">Memory role</label>
          <input id="assign-role-name" className="in" list="assign-role-options" value={roleName} onChange={(event) => setRoleName(event.target.value)}
            pattern="[a-z][a-z0-9_.:-]*" maxLength={100} placeholder="Role name" />
          <datalist id="assign-role-options">{roles?.items.map((name) => <option key={name} value={name} />)}</datalist>
        </>
      )}
      {problem && <p className="sm err" role="alert">{problem}</p>}
    </Modal>
  );
};

/**
 * Agents & identities (GET /api/identities). A person sees the agents bound
 * to them; an Admin sees the tenant's clients. Status (new, active, stale,
 * revoked), last use and 24-hour activity appear where the viewer may see
 * them: never a user agent's for an Admin. Owner names are never shown, only
 * whether an identity is bound and whether it is the viewer's.
 */
const IdentitiesPage: React.FC<{ route: HashRoute }> = ({ route }) => {
  const toast = useToast();
  const { me, role } = useApp();
  const isUser = role === 'user';
  const view = !isUser && route.params.get('view') === 'roles' ? 'roles' : 'identities';
  const status = pick(route.params.get('status'), STATUSES);
  const type = isUser ? '' : pick(route.params.get('type'), TYPES);
  const selectedId = route.params.get('id');
  const [q, setQ] = useState('');
  const [modal, setModal] = useState<null | 'create' | 'link' | 'role'>(null);
  const { data, error, loading, reload } = useApi(
    () => identitiesApi.identities({ status: status || undefined, type: type || undefined }),
    [status, type],
  );

  const setParam = (changes: Record<string, string | undefined>) => {
    const next = new URLSearchParams(route.params);
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    navigate(route.path, next, { replace: true });
  };

  const needle = q.trim().toLowerCase();
  const rows = (data?.items ?? [])
    .filter((i) => !needle || `${i.name ?? ''} ${i.client_id}`.toLowerCase().includes(needle))
    .sort((a, b) => Number(b.active) - Number(a.active) || (a.name ?? a.client_id).localeCompare(b.name ?? b.client_id));
  const selected = rows.find((r) => r.client_id === selectedId) ?? null;
  const filtered = Boolean(status || type || needle);
  const canCreate = Boolean(me?.capabilities.clients.can_create);

  const filters = (
    <div className="filters">
      <Seg<'' | IdentityStatus>
        label="Status"
        value={status}
        onChange={(v) => setParam({ status: v || undefined, id: undefined })}
        options={[{ value: '', label: 'All' }, { value: 'new', label: 'New' }, { value: 'active', label: 'Active' }, { value: 'stale', label: 'Stale' }, { value: 'revoked', label: 'Revoked' }]}
      />
      {!isUser && (
        <Seg<'' | IdentityType>
          label="Identity type"
          value={type}
          onChange={(v) => setParam({ type: v || undefined, id: undefined })}
          options={[{ value: '', label: 'All types' }, { value: 'user', label: 'User agents' }, { value: 'service', label: 'Service' }]}
        />
      )}
      <span className="in-icon">
        <Icon.Search size={15} />
        <label htmlFor="id-q" className="vh">
          Search identities
        </label>
        <input id="id-q" className="in" placeholder="Search name or ID" value={q} onChange={(e) => setQ(e.target.value)} />
      </span>
    </div>
  );

  const table =
    error && !data ? (
      <ErrorState error={error} onRetry={reload} />
    ) : loading && !data ? (
      <SkTable rows={6} cols={5} />
    ) : rows.length === 0 ? (
      <Empty
        title={filtered ? 'No identities match' : isUser ? 'No agents yet' : 'No identities yet'}
        action={
          !filtered &&
          (isUser ? (
            <button type="button" className="btn bp" onClick={() => setModal('link')}>
              Link an existing agent
            </button>
          ) : null)
        }
      >
        {filtered ? 'Clear a filter to see more.' : isUser ? 'Register an agent or link one you already run.' : 'Identities appear when an OAuth client is created.'}
      </Empty>
    ) : (
      <div className="scroll">
        <table className="tbl" style={{ minWidth: 640 }}>
          <thead>
            <tr>
              <th>Identity</th>
              <th>Type</th>
              <th>Owner</th>
              <th>Status</th>
              <th>Last used</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((i) => {
              const name = i.name || i.client_id;
              return (
                <tr
                  key={i.client_id}
                  data-identity={i.client_id}
                  className={`clickable ${selected?.client_id === i.client_id ? 'is-sel' : ''}`}
                  onClick={() => setParam({ id: i.client_id })}
                >
                  <td>
                    <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
                      <span className="idav" style={{ background: avatarColor(i.client_id) }} aria-hidden="true">
                        {initials(name)}
                      </span>
                      <div>
                        <button
                          type="button"
                          className="link-btn"
                          style={{ fontWeight: 600 }}
                          aria-pressed={selected?.client_id === i.client_id}
                          onClick={(e) => {
                            e.stopPropagation();
                            setParam({ id: i.client_id });
                          }}
                        >
                          {name}
                        </button>
                        <div className="mono muted sm">{i.client_id}</div>
                      </div>
                    </div>
                  </td>
                  <td>
                    <span className={`lbl id-type-${i.identity_type}`}>{TYPE_LABEL[i.identity_type] ?? i.identity_type}</span>
                  </td>
                  <td className={`sm ${i.bound ? '' : 'muted'}`}>{ownerText(i)}</td>
                  <td>
                    <StatusLabel identity={i} role={role} />
                  </td>
                  <td className={`sm ${activityVisible(role, i) ? '' : 'muted'}`}>{lastUsedText(i, role)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    );

  return (
    <>
      <PageHeader
        title={isUser ? 'My agents' : 'Agents & identities'}
        crumbs={[{ label: 'Agents & identities' }]}
        description={
          isUser
            ? 'The agents that act for you: their status, last use, the last 24 hours of activity and their API keys.'
            : 'Every OAuth client of this tenant: user agents that act for a person and service identities. Activity is shown for service identities only.'
        }
        actions={
          isUser ? (
            <>
              <button type="button" className="btn bs" onClick={() => setModal('link')}>
                Link an existing agent
              </button>
              <button type="button" className="btn bp" disabled={!canCreate} onClick={() => setModal('create')}>
                <Icon.Plus /> Register an agent
              </button>
            </>
          ) : (
            <>
              <button type="button" className="btn bs" onClick={() => setModal('role')}>Assign role</button>
              <button type="button" className="btn bp" disabled={!canCreate} onClick={() => setModal('create')}>
                <Icon.Plus /> New service client
              </button>
            </>
          )
        }
        tabs={!isUser ? (
          <Tabs
            label="Agents and roles"
            value={view}
            onChange={(next) => setParam({ view: next === 'roles' ? 'roles' : undefined, id: undefined })}
            tabs={[{ value: 'identities', label: 'Identities' }, { value: 'roles', label: 'Roles' }]}
          />
        ) : undefined}
      />
      <div className="body">
        {view === 'roles' ? (
          <>
            <AdminRoleDirectory />
            <p className="hint">To assign or revoke a role, open an agent in the Identities tab.</p>
          </>
        ) : (
          <>
            {filters}
            {!isUser && (
              <div className="alert" role="note">
                <Icon.Info size={16} />
                <span className="sm">
                  {PRIVATE_ACTIVITY} {status && status !== 'revoked' ? 'Filtering by this status lists service identities only.' : 'Owner names stay in the auth service.'}
                </span>
              </div>
            )}
            <div className={isUser ? 'row-wrap' : undefined}>
              <section className="card" style={{ flex: isUser ? '999 1 560px' : undefined, padding: '6px 12px', minWidth: 0 }}>
                {table}
                {data && <p className="hint" style={{ margin: '8px 4px' }}>
                  An identity is stale after {data.stale_after_days} days without use; new means never used yet.
                </p>}
              </section>
              {isUser && (
                <aside className="card id-panel" aria-label="Identity details" style={{ flex: '1 1 340px', minWidth: 0 }}>
                  {loading && !data ? <SkLines lines={8} /> : selected ? (
                    <IdentityPanel key={selected.client_id} row={selected} onClose={() => setParam({ id: undefined })} onChanged={reload} />
                  ) : <Empty compact title="Select an identity">See its owner, activity and API keys.</Empty>}
                </aside>
              )}
            </div>
            {!isUser && (
              <>
                <div className="row-wrap" style={{ marginTop: 18 }}>
                  <div style={{ flex: '1 1 360px', minWidth: 0 }}><AdminRoleDirectory compact /></div>
                  <section className="card" style={{ flex: '1 1 360px', minWidth: 0 }} aria-label="Credentials behind these identities">
                    <h2 data-h="3">Credentials behind these identities</h2>
                    <dl className="id-facts">
                      <dt>Service identities</dt><dd>{rows.filter((i) => i.identity_type === 'service').length}</dd>
                      <dt>User agents</dt><dd>{rows.filter((i) => i.identity_type === 'user').length}</dd>
                      <dt>Clients listed</dt><dd>{rows.length}</dd>
                    </dl>
                    <p className="hint">Counts reflect the current filters. Personal activity is not shown.</p>
                    <a href={buildHash('/clients')}>OAuth clients &amp; keys</a>
                  </section>
                </div>
                {selected && <aside className="card id-panel" aria-label="Identity details" style={{ marginTop: 18 }}>
                  <IdentityPanel key={selected.client_id} row={selected} onClose={() => setParam({ id: undefined })} onChanged={reload} />
                </aside>}
              </>
            )}
          </>
        )}
      </div>
      {modal === 'create' && <CreateClientModal onClose={() => setModal(null)} onCreated={() => reload()} />}
      {modal === 'role' && <AssignRoleModal onClose={() => setModal(null)} onAssigned={(clientId) => {
        setModal(null);
        setParam({ view: undefined, id: clientId });
        reload();
        toast(`Memory role assigned to ${clientId}.`);
      }} />}
      {modal === 'link' && (
        <LinkAgentModal
          onClose={() => setModal(null)}
          onLinked={(identity) => {
            setModal(null);
            toast(`${identity.client_id} is now linked to you.`);
            setParam({ id: identity.client_id, status: undefined });
            reload();
          }}
        />
      )}
    </>
  );
};

export default IdentitiesPage;
