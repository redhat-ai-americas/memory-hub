import React, { useState } from 'react';
import { accountsApi } from '@/api/accounts';
import { PageHeader, Tabs, useApp } from '@/components/Shell';
import { Empty, ErrorState, SkTable, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { AccountRow } from '@/types/accounts';
import { errorMessage } from '@/utils/format';

type Tab = 'people' | 'groups' | 'policy';

/** OpenShift grants decide access; the local profile can only be suspended. */
const Accounts: React.FC = () => {
  const { me } = useApp();
  const toast = useToast();
  const { data, error, loading, reload } = useApi(() => accountsApi.accounts(), []);
  const policy = useApi(() => accountsApi.policy(), []);
  const [tab, setTab] = useState<Tab>('people');
  const [query, setQuery] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [busy, setBusy] = useState<string | null>(null);

  const run = async (key: string, action: () => Promise<unknown>, message: string) => {
    setBusy(key);
    try {
      await action();
      toast(message);
      reload();
    } catch (cause) {
      toast(errorMessage(cause), 'err');
    } finally {
      setBusy(null);
    }
  };
  const rows = (data?.items ?? []).filter((row) =>
    (!roleFilter || row.role === roleFilter) && row.username.toLowerCase().includes(query.toLowerCase()),
  );
  const setRole = (row: AccountRow, role: 'admin' | 'user' | null) => {
    if (row.role_source === 'external') return;
    const description = role ? `Set ${row.username} to ${role === 'admin' ? 'platform admin' : 'user'}?` : `Remove direct dashboard access for ${row.username}?`;
    if (!window.confirm(description)) return;
    void run(row.username, () => role ? accountsApi.grant(row.username, role) : accountsApi.revokeGrant(row.username), 'Access updated.');
  };
  const setStatus = (row: AccountRow) => {
    if (!row.id || row.username === me?.username) return;
    const status = row.status === 'disabled' ? 'active' : 'disabled';
    if (!window.confirm(`${status === 'disabled' ? 'Suspend' : 'Restore'} ${row.username}'s dashboard profile?`)) return;
    void run(row.username, () => accountsApi.status(row.id!, status), `Profile ${status === 'disabled' ? 'suspended' : 'restored'}.`);
  };

  return <>
    <PageHeader title="Users & access" crumbs={[{ label: 'Users & access' }]}
      description="Dashboard roles come from OpenShift. Profile suspension is managed here; group membership is managed in OpenShift."
      tabs={<Tabs label="Users & access" value={tab} onChange={(value) => setTab(value as Tab)} tabs={[
        { value: 'people', label: 'People', count: data?.items.length ?? null },
        { value: 'groups', label: 'Groups', count: data?.group_grants.length ?? null },
        { value: 'policy', label: 'Access policy' },
      ]} />} />
    <div className="body">
      {error && !data ? <ErrorState error={error} onRetry={reload} /> : loading && !data ? <div className="card"><SkTable rows={6} cols={5} /></div> : tab === 'people' ? <>
        <div className="filters">
          <label htmlFor="account-search">Search people</label>
          <input id="account-search" className="in" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Username" />
          <label htmlFor="account-role">Role</label>
          <select id="account-role" className="in auto" value={roleFilter} onChange={(e) => setRoleFilter(e.target.value)}>
            <option value="">Any role</option><option value="admin">Platform admin</option><option value="user">User</option>
          </select>
        </div>
        <section className="card" aria-label="People">
          {!rows.length ? <Empty title="No people match">OpenShift grants and signed-in profiles appear here.</Empty> : <div className="scroll"><table className="tbl mid"><thead><tr>
            <th>Person</th><th>Role</th><th>Grant source</th><th>Profile</th><th>Actions</th>
          </tr></thead><tbody>{rows.map((row) => <tr key={row.username}>
            <td><b>{row.username}</b></td>
            <td>{row.role === 'admin' ? 'Platform admin' : row.role === 'user' ? 'User' : 'No direct role'}</td>
            <td>{row.role_source === 'external' ? 'External binding' : row.role_source === 'direct' ? 'Dashboard binding' : row.role_source === 'lists' ? 'Deployment list' : 'Profile only'}</td>
            <td>{row.status === 'not_signed_in' ? 'Not signed in' : row.status === 'disabled' ? 'Suspended' : 'Active'}</td>
            <td className="row-links">
              {policy.data?.signup_mode === 'rbac' && row.role_source !== 'external' && row.username !== me?.username && <>
                {row.role !== 'user' && <button className="link-btn" disabled={busy === row.username} onClick={() => setRole(row, 'user')}>Grant user</button>}
                {row.role !== 'admin' && <button className="link-btn" disabled={busy === row.username} onClick={() => setRole(row, 'admin')}>Grant admin</button>}
                {row.role && <button className="link-btn" disabled={busy === row.username} onClick={() => setRole(row, null)}>Remove grant</button>}
              </>}
              {row.id && row.username !== me?.username && <button className="link-btn" disabled={busy === row.username} onClick={() => setStatus(row)}>{row.status === 'disabled' ? 'Restore profile' : 'Suspend profile'}</button>}
              {row.username === me?.username && <span className="muted">Your account</span>}
            </td>
          </tr>)}</tbody></table></div>}
        </section>
        <p className="sm muted">{data?.note}</p>
      </> : tab === 'groups' ? <section className="card" aria-label="Group grants">
        <h2 data-h="3">OpenShift groups</h2>
        <p>Group members are managed in OpenShift. Individual members and their activity are not shown here.</p>
        {data?.group_grants.length ? <ul>{data.group_grants.map((grant) => <li key={`${grant.group}:${grant.role}`}>{grant.group} · {grant.role === 'admin' ? 'Platform admin' : 'User'}</li>)}</ul> : <Empty title="No group grants">Direct grants may still provide access.</Empty>}
      </section> : <section className="card" aria-label="Access policy">
        <h2 data-h="3">Access policy</h2>
        {policy.error ? <ErrorState error={policy.error} onRetry={policy.reload} /> : policy.data ? <dl>
          <dt>Role source</dt><dd>{policy.data.signup_mode === 'rbac' ? 'OpenShift RBAC' : 'Deployment lists'}</dd>
          <dt>Group membership</dt><dd>Managed in OpenShift</dd>
          <dt>Personal memory for admins</dt><dd>Never</dd>
        </dl> : <p>Loading policy…</p>}
      </section>}
    </div>
  </>;
};

export default Accounts;
