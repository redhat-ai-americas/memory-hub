import React, { useState } from 'react';
import { accountsApi } from '@/api/accounts';
import { PageHeader, Tabs, useApp } from '@/components/Shell';
import { Empty, ErrorState, Icon, SkTable, useToast } from '@/components/ui';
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
  const [statusFilter, setStatusFilter] = useState('');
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
    (!roleFilter || row.role === roleFilter)
    && (!statusFilter || row.status === statusFilter)
    && row.username.toLowerCase().includes(query.toLowerCase()),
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
      description={`People in ${me?.tenant_id ?? 'this tenant'}, their dashboard grants, and what each role can access. OpenShift manages group membership.`}
      actions={<button type="button" className="btn bp" disabled title="Invitations require a tenant invitation API; dashboard access is currently granted through OpenShift RBAC."><Icon.Plus /> Invite people</button>}
      tabs={<Tabs label="Users & access" value={tab} onChange={(value) => setTab(value as Tab)} tabs={[
        { value: 'people', label: 'People', count: data?.items.length ?? null },
        { value: 'groups', label: 'Groups', count: data?.group_grants.length ?? null },
        { value: 'policy', label: 'Access policy' },
      ]} />} />
    <div className="body">
      {error && !data ? <ErrorState error={error} onRetry={reload} /> : loading && !data ? <div className="card"><SkTable rows={6} cols={5} /></div> : tab === 'people' ? <>
        <div className="filters">
          <span className="in-icon"><Icon.Search size={15} />
            <label htmlFor="account-search" className="vh">Search people</label>
            <input id="account-search" className="in" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search people" />
          </span>
          <label htmlFor="account-role" className="vh">Role</label>
          <select id="account-role" className="in auto" value={roleFilter} onChange={(e) => setRoleFilter(e.target.value)}>
            <option value="">Role: any</option><option value="admin">Platform admin</option><option value="user">User</option>
          </select>
          <label htmlFor="account-status" className="vh">Status</label>
          <select id="account-status" className="in auto" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="">Status: any</option><option value="active">Active</option><option value="disabled">Suspended</option><option value="not_signed_in">Not signed in</option>
          </select>
        </div>
        <section className="card" aria-label="People">
          {!rows.length ? <Empty title="No people match">OpenShift grants and signed-in profiles appear here.</Empty> : <div className="scroll"><table className="tbl mid"><thead><tr>
            <th>Person</th><th>Tenant role</th><th>Grant source</th><th>Status</th><th>Actions</th>
          </tr></thead><tbody>{rows.map((row) => <tr key={row.username}>
            <td><b>{row.username}</b>{row.username === me?.username && <span className="sm muted"> (you)</span>}</td>
            <td>{row.role === 'admin' ? <span className="lbl role-pa">Platform admin</span> : row.role === 'user' ? <span className="lbl blue">User</span> : <span className="muted">No direct role</span>}</td>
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
        <AccessSummary mode={policy.data?.signup_mode} />
      </> : tab === 'groups' ? <section className="card" aria-label="Group grants">
        <h2 data-h="3">OpenShift groups</h2>
        <p>Group members are managed in OpenShift. Individual members and their activity are not shown here.</p>
        {data?.group_grants.length ? <ul>{data.group_grants.map((grant) => <li key={`${grant.group}:${grant.role}`}>{grant.group} · {grant.role === 'admin' ? 'Platform admin' : 'User'}</li>)}</ul> : <Empty title="No group grants">Direct grants may still provide access.</Empty>}
      </section> : <section aria-label="Access policy">
        {policy.error ? <ErrorState error={policy.error} onRetry={policy.reload} /> : policy.data ? <AccessSummary mode={policy.data.signup_mode} /> : <div className="card"><SkTable rows={3} cols={2} /></div>}
      </section>}
    </div>
  </>;
};

export default Accounts;

/** Keep the reference page's three policy cards while showing only enforced RBAC rules. */
const AccessSummary: React.FC<{ mode?: 'rbac' | 'lists' }> = ({ mode }) => <>
  <div className="acc-cards">
    <section className="card"><h2 data-h="3">Who can create an account</h2>
      <p className="sm muted">{mode === 'lists' ? 'Deployment lists' : 'OpenShift RBAC'} grants dashboard access. Group membership is managed in OpenShift.</p>
    </section>
    <section className="card"><h2 data-h="3">Admin access to memory content</h2>
      <p className="sm muted">Platform admins can moderate authorized shared scopes. Personal memory content is never readable to admins.</p>
      <div className="scope-checks"><span className="scope-check dis">Personal · unavailable</span></div>
    </section>
    <section className="card"><h2 data-h="3">What each role sees</h2>
      <ul className="role-sees"><li><span className="lbl blue">User</span> Own memory and member scopes</li>
        <li><span className="lbl role-pa">PA</span> Tenant controls and authorized metadata</li></ul>
    </section>
  </div>
  <div className="alert" role="note"><Icon.Info size={16} /><span className="sm">Dashboard administration never grants access to a person's memory or activity.</span></div>
</>;
