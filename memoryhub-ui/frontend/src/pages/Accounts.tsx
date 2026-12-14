import React, { useState } from 'react';
import { accountsApi } from '@/api/accounts';
import { PageHeader, Tabs, useApp } from '@/components/Shell';
import { Empty, ErrorState, Icon, Modal, SkTable, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import type { AccountRow } from '@/types/accounts';
import { errorMessage } from '@/utils/format';

type Tab = 'people' | 'teams' | 'invites' | 'policy';

/** OpenShift grants decide access; the local profile can only be suspended. */
const Accounts: React.FC = () => {
  const { me } = useApp();
  const toast = useToast();
  const { data, error, loading, reload } = useApi(() => accountsApi.accounts(), []);
  const policy = useApi(() => accountsApi.policy(), []);
  const invites = useApi(() => accountsApi.invites(), []);
  const [tab, setTab] = useState<Tab>('people');
  const [inviteOpen, setInviteOpen] = useState(false);
  const [inviteUsername, setInviteUsername] = useState('');
  const [createdLink, setCreatedLink] = useState<string | null>(null);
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

  const createInvite = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy('invite');
    try {
      const created = await accountsApi.createInvite(inviteUsername.trim());
      setCreatedLink(`${window.location.origin}${window.location.pathname}#/invite?code=${encodeURIComponent(created.code)}`);
      setInviteUsername('');
      setInviteOpen(false);
      invites.reload();
      toast('Invitation created. Share the link with the named SSO user.');
    } catch (cause) {
      toast(errorMessage(cause), 'err');
    } finally {
      setBusy(null);
    }
  };

  return <>
    <PageHeader title="Users & access" crumbs={[{ label: 'Users & access' }]}
      description={`People in ${me?.tenant_id ?? 'this tenant'}, OpenShift role assignments, invitations, and what each role can do.`}
      actions={<button type="button" className="btn bp" onClick={() => { setTab('invites'); setInviteOpen(true); }}><Icon.Plus /> Invite people</button>}
      tabs={<Tabs label="Users & access" value={tab} onChange={(value) => setTab(value as Tab)} tabs={[
        { value: 'people', label: 'People', count: data?.items.length ?? null },
        { value: 'teams', label: 'Teams', count: data?.group_grants.length ?? null },
        { value: 'invites', label: 'Invites', count: invites.data?.items.filter((item) => item.state === 'open').length ?? null },
        { value: 'policy', label: 'Sign-up & privacy policy' },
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
          {!rows.length ? <Empty title="No people match">OpenShift grants and signed-in profiles appear here.</Empty> : <div className="scroll"><table className="tbl mid accounts-people-table"><colgroup>
            <col className="account-person-col" /><col className="account-role-col" /><col className="account-source-col" /><col className="account-status-col" /><col className="account-actions-col" />
          </colgroup><thead><tr>
            <th>Person</th><th>Tenant role</th><th>Grant source</th><th>Status</th><th>Actions</th>
          </tr></thead><tbody>{rows.map((row) => <tr key={row.username}>
            <td><b>{row.username}</b>{row.username === me?.username && <span className="sm muted"> (you)</span>}</td>
            <td>{row.role === 'admin' ? <span className="lbl role-pa">Platform admin</span> : row.role === 'user' ? <span className="lbl blue">User</span> : <span className="muted">No direct role</span>}</td>
            <td>{row.role_source === 'external' ? 'External binding' : row.role_source === 'direct' ? 'Dashboard binding' : row.role_source === 'lists' ? 'Deployment list' : 'Profile only'}</td>
            <td>{row.status === 'not_signed_in' ? 'Not signed in' : row.status === 'disabled' ? 'Suspended' : 'Active'}</td>
            <td className="account-actions">
              <span className="row-links">
              {policy.data?.signup_mode === 'rbac' && row.role_source !== 'external' && row.username !== me?.username && <>
                {row.role !== 'user' && <button className="link-btn" disabled={busy === row.username} onClick={() => setRole(row, 'user')}>Grant user</button>}
                {row.role !== 'admin' && <button className="link-btn" disabled={busy === row.username} onClick={() => setRole(row, 'admin')}>Grant admin</button>}
                {row.role && <button className="link-btn" disabled={busy === row.username} onClick={() => setRole(row, null)}>Remove grant</button>}
              </>}
              {row.id && row.username !== me?.username && <button className="link-btn" disabled={busy === row.username} onClick={() => setStatus(row)}>{row.status === 'disabled' ? 'Restore profile' : 'Suspend profile'}</button>}
              {row.username === me?.username && <span className="muted">Your account</span>}
              </span>
            </td>
          </tr>)}</tbody></table></div>}
        </section>
      </> : tab === 'invites' ? <section className="card" aria-label="Invitations" style={{ padding: 0 }}>
        {invites.error ? <ErrorState error={invites.error} onRetry={invites.reload} /> : invites.loading && !invites.data ? <div style={{ padding: 24 }}><SkTable rows={3} cols={4} /></div> : invites.data?.items.length ?
          <div className="scroll"><table className="tbl mid"><thead><tr><th>SSO username</th><th>State</th><th>Expires</th><th>Action</th></tr></thead>
            <tbody>{invites.data.items.map((item) => <tr key={item.id}><td>{item.username}</td><td>{item.state}</td>
              <td>{new Date(item.expires_at).toLocaleDateString()}</td><td>{item.state === 'open' &&
                <button type="button" className="link-btn" disabled={busy === item.id} onClick={() => {
                  if (window.confirm(`Revoke the invitation for ${item.username}?`))
                    void run(item.id, () => accountsApi.revokeInvite(item.id), 'Invitation revoked.').then(() => invites.reload());
                }}>Revoke</button>}</td></tr>)}</tbody></table></div>
          : <Empty title="No invites yet" action={<button type="button" className="btn bs" onClick={() => setInviteOpen(true)}>Invite people</button>}>
            Invite codes are single-use and expire. Invited people skip the approval queue.
          </Empty>}
      </section> : tab === 'teams' ? <section className="card" aria-label="Teams">
        <h2 data-h="3">Teams</h2>
        <p>Team membership is managed in OpenShift. Individual members and their activity are not shown here.</p>
        {data?.group_grants.length ? <ul>{data.group_grants.map((grant) => <li key={`${grant.group}:${grant.role}`}>{grant.group} · {grant.role === 'admin' ? 'Platform admin' : 'User'}</li>)}</ul> : <Empty title="No teams">Direct dashboard grants may still provide access.</Empty>}
      </section> : <section className="card" aria-label="Sign-up and privacy policy">
        <h2 data-h="3">Sign-up & privacy policy</h2>
        {policy.error ? <ErrorState error={policy.error} onRetry={policy.reload} /> : policy.data ? <div className="account-policy-grid">
          <section className="account-policy-block" aria-labelledby="account-creation-title">
            <h3 id="account-creation-title">Who can create an account</h3>
            {policy.data.signup_mode === 'rbac' ? <>
              <p>Only a platform admin can invite someone to MemoryHub. Enter the person’s OpenShift SSO username.</p>
              <p>After the person signs in through OpenShift and accepts the invitation, MemoryHub creates their dashboard role binding in OpenShift RBAC.</p>
              <p className="sm muted">The cluster’s identity provider manages the OpenShift login account and credentials.</p>
              <button type="button" className="btn bs" onClick={() => { setTab('invites'); setInviteOpen(true); }}>
                <Icon.Plus /> Invite an OpenShift user
              </button>
            </> : <>
              <p>Dashboard access follows deployment-managed user lists. An OpenShift administrator must add each username to the configured list.</p>
              <p className="sm muted">This deployment is not using OpenShift role assignments for direct account access.</p>
            </>}
          </section>
          <section className="account-policy-block" aria-labelledby="account-roles-title">
            <h3 id="account-roles-title">What each role can do</h3>
            <div className="account-role-summary">
              <span className="lbl blue">User</span>
              <p>Manage personal memories and owned agents. Read shared project, role, campaign, organizational, and enterprise memories where membership and policy allow.</p>
            </div>
            <div className="account-role-summary">
              <span className="lbl role-pa">Platform admin</span>
              <p>Manage dashboard access and tenant identities, and moderate shared scopes granted by OpenShift and tenant policy. Personal memories and individual activity stay private to their owners.</p>
            </div>
          </section>
        </div> : <SkTable rows={3} cols={2} />}
      </section>}
    </div>
    {inviteOpen && <Modal title="Invite people" onClose={() => setInviteOpen(false)} actions={<>
      <button type="submit" form="create-invitation" className="btn bp" disabled={busy === 'invite'}>{busy === 'invite' ? 'Creating…' : 'Create invitation'}</button>
      <button type="button" className="btn bg" onClick={() => setInviteOpen(false)}>Cancel</button>
    </>}>
      <p className="sm muted">Invite a specific OpenShift SSO username. Their user role is granted after they sign in and accept the link. The code expires after seven days and can only be used once.</p>
      <form id="create-invitation" onSubmit={(event) => void createInvite(event)}>
        <div className="f"><label htmlFor="invite-username">SSO username</label>
          <input id="invite-username" className="in" value={inviteUsername} maxLength={255}
            onChange={(event) => setInviteUsername(event.target.value)} required /></div>
      </form>
    </Modal>}
    {createdLink && <Modal title="Invitation created" onClose={() => setCreatedLink(null)} actions={<>
      <button type="button" className="btn bp" onClick={() => void navigator.clipboard.writeText(createdLink).then(() => { toast('Link copied.'); setCreatedLink(null); }, () => toast('Select and copy the link.', 'err'))}>Copy invitation link</button>
      <button type="button" className="btn bg" onClick={() => setCreatedLink(null)}>Close</button>
    </>}>
      <p className="sm">Copy and send this link to the invited SSO user. It will not be shown again after closing.</p>
      <input className="in" readOnly aria-label="Invitation link" value={createdLink} onFocus={(event) => event.target.select()} />
    </Modal>}
  </>;
};

export default Accounts;
