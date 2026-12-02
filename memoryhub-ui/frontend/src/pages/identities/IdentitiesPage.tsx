import React, { useState } from 'react';
import { identitiesApi } from '@/api/identities';
import { PageHeader, Tabs, useApp } from '@/components/Shell';
import { Empty, ErrorState, Icon, Modal, Seg, SkLines, SkTable, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { navigate, type HashRoute } from '@/hooks/useHashRoute';
import type { IdentityStatus } from '@/types/identities';
import { avatarColor, errorMessage, initials } from '@/utils/format';
import { CreateClientModal } from '../Clients';
import { AdminDirectory } from './AdminDirectory';
import { IdentityPanel } from './IdentityPanel';
import { LinkAgentModal } from './LinkAgentModal';
import { activityVisible, lastUsedText, ownerText, StatusLabel, TYPE_LABEL } from './shared';

const STATUSES: IdentityStatus[] = ['new', 'active', 'stale', 'revoked'];

const pick = <T extends string>(value: string | null, allowed: readonly T[]): T | '' => (allowed.includes(value as T) ? (value as T) : '');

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
  const selectedId = route.params.get('id');
  const [q, setQ] = useState('');
  const [modal, setModal] = useState<null | 'create' | 'link' | 'role'>(null);
  const { data, error, loading, reload } = useApi(
    () => identitiesApi.identities(isUser ? { status: status || undefined } : {}),
    [isUser, status],
  );
  const accounts = useApi(
    () => isUser ? Promise.resolve({ items: [] }) : identitiesApi.people(),
    [isUser],
  );
  const roleDirectory = useApi(
    () => isUser ? Promise.resolve({ items: [], roles: [], subject_roles: {} })
      : identitiesApi.roleScopes(accounts.data?.items.map((account) => account.username) ?? []),
    [isUser, accounts.data],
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
  const filtered = Boolean(status || needle);
  const canCreate = Boolean(me?.capabilities.clients.can_create);

  const filters = (
    <div className="filters">
      <Seg<'' | IdentityStatus>
        label="Status"
        value={status}
        onChange={(v) => setParam({ status: v || undefined, id: undefined })}
        options={[{ value: '', label: 'All' }, { value: 'new', label: 'New' }, { value: 'active', label: 'Active' }, { value: 'stale', label: 'Stale' }, { value: 'revoked', label: 'Revoked' }]}
      />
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
            : 'Every identity that can call MemoryHub in this tenant: people, user agents and service identities, with their roles and status. OAuth clients, keys and trusted issuers have their own screen.'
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
                <Icon.Plus /> New service identity
              </button>
            </>
          )
        }
        tabs={!isUser ? (
          <Tabs
            label="Agents and roles"
            value={view}
            onChange={(next) => setParam({ view: next === 'roles' ? 'roles' : undefined, id: undefined })}
            tabs={[{ value: 'identities', label: 'Identities', count: (data?.items.length ?? 0) + (accounts.data?.items.length ?? 0) }, { value: 'roles', label: 'Roles', count: roleDirectory.data?.items.length ?? null }]}
          />
        ) : undefined}
      />
      <div className="body">
        {!isUser ? (
          <AdminDirectory
            clients={data?.items ?? []}
            accounts={accounts.data?.items ?? []}
            roles={roleDirectory.data?.roles ?? []}
            subjectRoles={roleDirectory.data?.subject_roles ?? {}}
            serviceApiKeys={data?.service_api_keys ?? null}
            view={view}
            selectedId={selectedId}
            clientError={error}
            accountError={accounts.error}
            loading={loading || accounts.loading}
            onRetry={() => { reload(); accounts.reload(); roleDirectory.reload(); }}
            onSelect={(id) => setParam({ id: id ?? undefined })}
            onChanged={() => { reload(); roleDirectory.reload(); }}
          />
        ) : (
          <>
            {filters}
            <div className="row-wrap">
              <section className="card" style={{ flex: '999 1 560px', padding: '6px 12px', minWidth: 0 }}>
                {table}
                {data && <p className="hint" style={{ margin: '8px 4px' }}>
                  An identity is stale after {data.stale_after_days} days without use; new means never used yet.
                </p>}
              </section>
              <aside className="card id-panel" aria-label="Identity details" style={{ flex: '1 1 340px', minWidth: 0 }}>
                {loading && !data ? <SkLines lines={8} /> : selected ? (
                  <IdentityPanel key={selected.client_id} row={selected} onClose={() => setParam({ id: undefined })} onChanged={reload} />
                ) : <Empty compact title="Select an identity">See its owner, activity and API keys.</Empty>}
              </aside>
            </div>
          </>
        )}
      </div>
      {modal === 'create' && <CreateClientModal onClose={() => setModal(null)} onCreated={() => reload()} />}
      {modal === 'role' && <AssignRoleModal onClose={() => setModal(null)} onAssigned={(clientId) => {
        setModal(null);
        setParam({ view: undefined, id: clientId });
        reload();
        roleDirectory.reload();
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
