import React, { useState } from 'react';
import { identitiesApi } from '@/api/identities';
import { PageHeader, Tabs, useApp } from '@/components/Shell';
import { Empty, ErrorState, Icon, Seg, SkLines, SkTable, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { navigate, type HashRoute } from '@/hooks/useHashRoute';
import type { AdminIdentityDirectoryRow, IdentitiesResponse, IdentityStatus, IdentityView } from '@/types/identities';
import { avatarColor, initials } from '@/utils/format';
import { CreateClientModal } from '../Clients';
import { AdminDirectory } from './AdminDirectory';
import { IdentityPanel } from './IdentityPanel';
import { LinkAgentModal } from './LinkAgentModal';
import { RoleAssignmentModal } from './RoleAssignmentModal';
import { activityVisible, lastUsedText, ownerText, StatusLabel, TYPE_LABEL } from './shared';

const STATUSES: IdentityStatus[] = ['new', 'active', 'stale', 'revoked'];

const pick = <T extends string>(value: string | null, allowed: readonly T[]): T | '' => (allowed.includes(value as T) ? (value as T) : '');

/**
 * Agents & identities (GET /api/identities). A person sees the agents bound
 * to them. Admin directory rows have a deliberate metadata-only projection:
 * status, last call and who an identity acts for. Detail, keys and personal
 * memory remain inaccessible to Admins.
 */
const IdentitiesPage: React.FC<{ route: HashRoute }> = ({ route }) => {
  const toast = useToast();
  const { me, role } = useApp();
  const isUser = role === 'user';
  const view = !isUser && route.params.get('view') === 'roles' ? 'roles' : 'identities';
  const status = pick(route.params.get('status'), STATUSES);
  const selectedId = route.params.get('id');
  const [q, setQ] = useState('');
  const [modal, setModal] = useState<null | 'create' | 'link'>(null);
  const [roleDialog, setRoleDialog] = useState<'new' | { kind: 'person' | 'client'; id: string } | null>(null);
  const { data, error, loading, reload } = useApi<IdentitiesResponse<IdentityView | AdminIdentityDirectoryRow>>(
    () => isUser
      ? identitiesApi.identities<IdentityView>({ status: status || undefined })
      : identitiesApi.identities<AdminIdentityDirectoryRow>({}),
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

  const userItems = (data?.items ?? []).filter(
    (item): item is IdentityView => 'scopes' in item,
  );
  const adminItems = (data?.items ?? []).filter(
    (item): item is AdminIdentityDirectoryRow => !('scopes' in item),
  );
  const needle = q.trim().toLowerCase();
  const rows = userItems
    .filter((i) => !needle || `${i.name ?? ''} ${i.client_id}`.toLowerCase().includes(needle))
    .sort((a, b) => Number(b.status !== 'revoked') - Number(a.status !== 'revoked')
      || (a.name ?? a.client_id).localeCompare(b.name ?? b.client_id));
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
            : 'People, user agents and service identities in this tenant, with memory roles and operational status. Personal memories and detailed activity stay private.'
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
              <button type="button" className="btn bs" onClick={() => setRoleDialog('new')}>Assign role</button>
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
            clients={adminItems}
            accounts={accounts.data?.items ?? []}
            roles={roleDirectory.data?.roles ?? []}
            subjectRoles={roleDirectory.data?.subject_roles ?? {}}
            serviceApiKeys={data?.service_api_keys ?? null}
            view={view}
            clientError={error}
            accountError={accounts.error}
            loading={loading || accounts.loading}
            onRetry={() => { reload(); accounts.reload(); roleDirectory.reload(); }}
            onEditRoles={(kind, id) => setRoleDialog({ kind, id })}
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
      {roleDialog && <RoleAssignmentModal
        key={typeof roleDialog === 'string' ? 'new-role' : `${roleDialog.kind}:${roleDialog.id}`}
        people={accounts.data?.items ?? []}
        identities={adminItems}
        initial={typeof roleDialog === 'string' ? undefined : roleDialog}
        onClose={() => setRoleDialog(null)}
        onChanged={() => { reload(); roleDirectory.reload(); }}
      />}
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
