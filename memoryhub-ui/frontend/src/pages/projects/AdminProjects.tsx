import React, { useState } from 'react';
import { projectsApi, teamsApi } from '@/api/projects';
import { PageHeader, Tabs, useApp } from '@/components/Shell';
import { PeoplePicker } from '@/components/PeoplePicker';
import { Empty, ErrorState, Icon, Modal, SkLines, SkTable, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash, navigate, type HashRoute } from '@/hooks/useHashRoute';
import type { CampaignRow, ProjectDetail, ProjectRole, ProjectRow } from '@/types/projects';
import { errorMessage, fmtInt, fmtRelative } from '@/utils/format';
import { ConfirmModal } from '../common';
import { LockIcon } from '../MemoryGraph';
import {
  ArchivedNotice,
  CampaignsCard,
  FocusHistory,
  LifecycleModal,
  MANAGER_ROLES,
  owners,
  PolicyCard,
  ProjectStatsGrid,
  ProjectTeamsCard,
  QuotaBar,
  RIGHTS,
  RoleBadge,
  SettingsModal,
  useProjectRoles,
} from './shared';
import { TeamForm, TeamPanel, TeamsTable } from './teams';

type Kind = 'projects' | 'teams' | 'campaigns' | 'archived';

const accessLabel = (p: ProjectRow) =>
  p.my_role && MANAGER_ROLES.includes(p.my_role) ? (
    <RoleBadge role={p.my_role} />
  ) : p.my_role ? (
    <span className="lbl s-project">{p.my_role_label ?? p.my_role} · content</span>
  ) : (
    <span className="lbl g">
      <LockIcon size={11} /> Metadata only
    </span>
  );

/**
 * Projects & teams for platform admins. Admins create projects and teams; in
 * projects where they hold a managing role they change settings, roles,
 * archive state, campaigns and team links. Managing a project does not open
 * its memories: content follows membership.
 */
const AdminProjects: React.FC<{ route: HashRoute }> = ({ route }) => {
  const toast = useToast();
  const raw = route.params.get('kind');
  const kind: Kind = raw === 'teams' || raw === 'campaigns' || raw === 'archived' ? raw : 'projects';
  const projects = useApi(() => projectsApi.list(false), []);
  const teams = useApi(() => teamsApi.list(false), []);
  const campaigns = useApi(() => projectsApi.campaigns(), []);
  const [modal, setModal] = useState<null | 'project' | 'team'>(null);
  const [campaignEditor, setCampaignEditor] = useState<CampaignRow | null | undefined>();
  const [token, setToken] = useState(0);
  const all = projects.data?.items ?? [];
  const rows = all.filter((p) => (kind === 'archived' ? p.archived : !p.archived));
  const selected = rows.find((p) => p.name === route.params.get('project')) ?? rows[0] ?? null;
  const teamRows = teams.data?.items ?? [];
  const selTeam = teamRows.find((t) => t.id === route.params.get('team')) ?? teamRows[0] ?? null;
  const campaignRows = campaigns.data?.items ?? [];

  const setParam = (changes: Record<string, string | undefined>) => {
    const next = new URLSearchParams(route.params);
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    navigate('/projects', next, { replace: true });
  };
  const reloadAll = () => {
    projects.reload();
    teams.reload();
    campaigns.reload();
    setToken((t) => t + 1);
  };

  return (
    <>
      <PageHeader
        title="Projects & teams"
        description="Create projects and teams; in projects you manage, set quotas, policies and roles, archive and delete, and link campaigns and teams. Managing a project does not let you read its memory — that follows membership."
        actions={
          <>
            {kind === 'campaigns' && (
              <button type="button" className="btn bs" onClick={() => setCampaignEditor(null)}>
                Create campaign
              </button>
            )}
            {teams.data?.can_create && (
              <button type="button" className="btn bs" onClick={() => setModal('team')}>
                Create team
              </button>
            )}
            {projects.data?.can_create && (
              <button type="button" className="btn bp" onClick={() => setModal('project')}>
                <Icon.Plus />
                Create project
              </button>
            )}
          </>
        }
        tabs={
          <Tabs
            label="Kind"
            value={kind}
            onChange={(k) => navigate('/projects', k === 'projects' ? undefined : { kind: k }, { replace: true })}
            tabs={[
              { value: 'projects', label: 'Projects', count: projects.data ? all.filter((p) => !p.archived).length : null },
              { value: 'teams', label: 'Teams', count: teams.data ? teamRows.length : null },
              { value: 'campaigns', label: 'Campaigns', count: campaigns.data ? campaignRows.length : null },
              { value: 'archived', label: 'Archived', count: projects.data ? all.filter((p) => p.archived).length : null },
            ]}
          />
        }
      />
      <div className="body">
        {kind === 'projects' || kind === 'archived' ? (
          <>
            <section className="card" style={{ padding: '6px 14px 4px' }}>
              {projects.error && !projects.data ? (
                <ErrorState error={projects.error} onRetry={projects.reload} />
              ) : projects.loading && !projects.data ? (
                <SkTable rows={5} cols={7} />
              ) : rows.length === 0 ? (
                <Empty title={kind === 'archived' ? 'No archived projects' : 'No projects yet'}>
                  {kind === 'archived' ? 'Archived projects are read-only and can be unarchived here.' : 'Create a project for each shared context and add its members.'}
                </Empty>
              ) : (
                <div className="scroll">
                  <table className="tbl proj-tbl" style={{ minWidth: 900 }}>
                    <thead>
                      <tr>
                        <th>Project</th>
                        <th>Owner</th>
                        <th>Members</th>
                        <th>Memories</th>
                        <th>Quota</th>
                        <th>Your access</th>
                        <th>Status</th>
                        <th>
                          <span className="vh">Manage</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((p) => (
                        <tr key={p.name} className={`clickable ${p.name === selected?.name ? 'is-sel' : ''}`} onClick={() => setParam({ project: p.name })}>
                          <td>
                            <span className="b6">{p.name}</span>
                            {p.invite_only && <span className="lbl g" style={{ marginLeft: 6 }}>invite-only</span>}
                            {p.description && <div className="hint ellipsis" style={{ maxWidth: 260 }}>{p.description}</div>}
                          </td>
                          <td className="sm">{p.owners ? (p.owners.length ? p.owners.join(', ') : 'No owner') : 'Not reported'}</td>
                          <td>{fmtInt(p.members)}</td>
                          <td>{fmtInt(p.memories)}</td>
                          <td style={{ minWidth: 120 }}>
                            <QuotaBar row={p} />
                          </td>
                          <td>{accessLabel(p)}</td>
                          <td>
                            {p.archived ? (
                              <span className="lbl g" title={p.archived_by ? `Archived by ${p.archived_by}` : undefined}>
                                Archived
                              </span>
                            ) : (
                              <span className="lbl grn">Active</span>
                            )}
                          </td>
                          <td onClick={(e) => e.stopPropagation()}>
                            <a className="sm" href={buildHash(`/project/${encodeURIComponent(p.name)}`)}>
                              Open
                            </a>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
            {selected && <ProjectPanel key={`${selected.name}-${token}`} name={selected.name} teams={teamRows} onChanged={reloadAll} onDeleted={() => { setParam({ project: undefined }); reloadAll(); }} />}
          </>
        ) : kind === 'teams' ? (
          <div className="row-wrap">
            <section className="card" style={{ flex: '999 1 560px', padding: '6px 14px 4px' }}>
              {teams.error && !teams.data ? (
                <ErrorState error={teams.error} onRetry={teams.reload} />
              ) : teams.loading && !teams.data ? (
                <SkTable rows={4} cols={4} />
              ) : teamRows.length === 0 ? (
                <Empty title="No teams yet">A team is a group of people. Link it to the projects it works on; project access still comes from membership.</Empty>
              ) : (
                <TeamsTable teams={teamRows} active={selTeam?.id ?? null} onSelect={(id) => setParam({ team: id })} />
              )}
            </section>
            {selTeam && (
              <div style={{ flex: '1 1 380px', minWidth: 0 }}>
                <TeamPanel key={`${selTeam.id}-${token}`} id={selTeam.id} onChanged={reloadAll} onDeleted={() => { setParam({ team: undefined }); reloadAll(); }} />
              </div>
            )}
          </div>
        ) : (
          <CampaignsList state={campaigns} rows={campaignRows} onEdit={setCampaignEditor} />
        )}
      </div>
      {modal === 'project' && (
        <ProjectForm
          onClose={() => setModal(null)}
          onSaved={(name) => {
            toast(`Project ${name} created. You own it.`);
            reloadAll();
            setParam({ kind: undefined, project: name });
          }}
        />
      )}
      {modal === 'team' && (
        <TeamForm
          onClose={() => setModal(null)}
          onSaved={(id) => {
            reloadAll();
            navigate('/projects', { kind: 'teams', team: id }, { replace: true });
          }}
        />
      )}
      {campaignEditor !== undefined && (
        <CampaignForm
          campaign={campaignEditor}
          onClose={() => setCampaignEditor(undefined)}
          onSaved={() => { campaigns.reload(); toast('Campaign saved.'); }}
        />
      )}
    </>
  );
};

const CampaignsList: React.FC<{
  state: { loading: boolean; error: Error | null; data: unknown; reload: () => void };
  rows: CampaignRow[];
  onEdit: (campaign: CampaignRow) => void;
}> = ({ state, rows, onEdit }) => (
  <section className="card" style={{ padding: '6px 14px 4px' }}>
    {state.error && !state.data ? (
      <ErrorState error={state.error} onRetry={state.reload} />
    ) : state.loading && !state.data ? (
      <SkTable rows={3} cols={4} />
    ) : rows.length === 0 ? (
      <Empty title="No campaigns yet">Campaigns group projects under one policy and memory lifetime for a bounded initiative.</Empty>
    ) : (
      <table className="tbl">
        <thead>
          <tr>
            <th>Campaign</th>
            <th>Status</th>
            <th>Default lifetime</th>
            <th>Enrolled projects</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((c) => (
            <tr key={c.id}>
              <td>
                <span className="b6">{c.name}</span>
                <div className="sm muted">{c.description || '—'}</div>
              </td>
              <td>
                <span className={`lbl ${c.status === 'active' ? 'grn' : 'g'}`}>{c.status}</span>
              </td>
              <td className="sm">{c.default_ttl_days ? `${c.default_ttl_days} days` : 'None'}</td>
              <td>
                <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                  {c.projects.length ? c.projects.map((p) => <a key={p} className="lbl s-project link-plain" href={buildHash('/projects', { project: p })}>{p}</a>) : <span className="sm muted">None</span>}
                </div>
              </td>
              <td>{c.status === 'active' && <button type="button" className="btn bg sm" onClick={() => onEdit(c)}>Edit</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    )}
    <p className="hint" style={{ margin: '10px 0' }}>Enroll a project from its own panel. Completing or archiving a campaign stops new enrollments.</p>
  </section>
);

const CampaignForm: React.FC<{
  campaign: CampaignRow | null;
  onClose: () => void;
  onSaved: () => void;
}> = ({ campaign, onClose, onSaved }) => {
  const [name, setName] = useState(campaign?.name ?? '');
  const [description, setDescription] = useState(campaign?.description ?? '');
  const [ttl, setTtl] = useState(campaign?.default_ttl_days?.toString() ?? '');
  const [status, setStatus] = useState<'active' | 'completed' | 'archived'>('active');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const values = { description: description.trim() || null, default_ttl_days: ttl ? Number(ttl) : null };
      if (campaign) await projectsApi.updateCampaign(campaign.id, { ...values, status });
      else await projectsApi.createCampaign({ name: name.trim(), ...values });
      onSaved();
      onClose();
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  };
  return <Modal title={campaign ? `Edit ${campaign.name}` : 'Create campaign'} onClose={onClose}>
    <form onSubmit={save} style={{ display: 'grid', gap: 14 }}>
      {!campaign && <label className="f">Name<input className="in" required maxLength={255} value={name} onChange={(event) => setName(event.target.value)} /></label>}
      <label className="f">Description<input className="in" maxLength={4000} value={description} onChange={(event) => setDescription(event.target.value)} /></label>
      <label className="f">Default lifetime in days<input className="in" type="number" min={1} max={3650} value={ttl} onChange={(event) => setTtl(event.target.value)} placeholder="No default" /></label>
      {campaign && <label className="f">Status<select className="in" value={status} onChange={(event) => setStatus(event.target.value as typeof status)}>
        <option value="active">Active</option><option value="completed">Completed</option><option value="archived">Archived</option>
      </select></label>}
      {campaign && status !== 'active' && <p className="hint">This change cannot be reversed from the dashboard.</p>}
      {error && <div className="alert err-a">{error}</div>}
      <div className="modal-actions"><button className="btn bp" type="submit" disabled={busy}>{campaign ? 'Save campaign' : 'Create campaign'}</button>
        <button className="btn bg" type="button" onClick={onClose}>Cancel</button></div>
    </form>
  </Modal>;
};

/** One project for an admin: stats, members and roles, settings, lifecycle, campaigns and teams. */
const ProjectPanel: React.FC<{ name: string; teams: { id: string; name: string }[]; onChanged?: () => void; onDeleted?: () => void }> = ({ name, teams, onChanged, onDeleted }) => {
  const toast = useToast();
  const { me } = useApp();
  const roles = useProjectRoles();
  const { data, error, loading, reload } = useApi<ProjectDetail>(() => projectsApi.get(name), [name]);
  const [modal, setModal] = useState<null | 'member' | 'settings' | 'archive' | 'unarchive' | 'delete'>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  if (error && !data)
    return (
      <div className="card">
        <ErrorState error={error} onRetry={reload} compact />
      </div>
    );
  if (loading && !data)
    return (
      <div className="card">
        <SkLines lines={8} />
      </div>
    );
  if (!data) return null;
  const changed = () => {
    reload();
    onChanged?.();
  };
  const changeRole = async (userId: string, role: ProjectRole) => {
    try {
      const res = await projectsApi.setRole(data.name, userId, role);
      toast(`${userId} is now ${res.role_label} of ${data.name}.`);
      changed();
    } catch (e) {
      toast(errorMessage(e), 'err');
      reload();
    }
  };
  // Owner can be granted or taken away only by an owner.
  const roleChoices = (current: string) => roles.filter((r) => data.can_grant_owner || (r.role !== 'owner' && current !== 'owner'));
  const projectOwners = owners(data);

  return (
    <div className="detail-grid">
      <div style={{ flex: '999 1 560px', minWidth: 0, display: 'flex', flexDirection: 'column', gap: 20 }}>
        <section className="card">
          <div className="ch" style={{ alignItems: 'flex-start' }}>
            <div>
              <span className="lbl s-project">Project</span>
              <h2 data-h="3" style={{ fontSize: 20, marginTop: 8 }}>
                {data.name}
              </h2>
              <div className="sm muted">
                {projectOwners.length ? `Owner ${projectOwners.join(', ')}` : 'No owner: project managers delete it'}
                {data.last_write && ` · last write ${fmtRelative(data.last_write).toLowerCase()}`}
              </div>
            </div>
            {data.my_role ? <span className="lbl blue lg">Your role: {data.my_role_label}</span> : <span className="lbl g lg">Not a member</span>}
          </div>
          <ArchivedNotice row={data} />
          {data.description && <p className="sm muted" style={{ margin: '0 0 12px' }}>{data.description}</p>}
          <ProjectStatsGrid row={data} />
        </section>

        <section className="card">
          <div className="ch">
            <h2 data-h="3">Members and roles</h2>
            {data.can_manage && (
              <button type="button" className="btn bs sm" onClick={() => setModal('member')}>
                <Icon.Plus />
                Add member
              </button>
            )}
          </div>
          {!data.can_manage && (
            <p className="hint" style={{ margin: '0 0 10px' }}>
              {data.archived ? 'Archived: members and roles are read-only until it is unarchived.' : 'Only an owner or project manager of this project changes members and roles.'}
            </p>
          )}
          {data.members_list.length === 0 ? (
            <p className="sm muted">No members yet.</p>
          ) : (
            <div className="scroll">
              <table className="tbl" style={{ minWidth: 560 }}>
                <thead>
                  <tr>
                    <th>Member</th>
                    <th>Project role</th>
                    <th>Read</th>
                    <th>Write</th>
                    <th>Manage</th>
                    <th>
                      <span className="vh">Remove</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.members_list.map((m) => {
                    const [r, w, mg] = RIGHTS[m.role] ?? [true, false, false];
                    const tick = (on: boolean) => (on ? <span className="ok" aria-label="yes">✓</span> : <span className="muted" aria-label="no">–</span>);
                    const choices = roleChoices(m.role);
                    const editable = data.can_manage && choices.some((c) => c.role === m.role);
                    return (
                      <tr key={m.user_id}>
                        <td>
                          {m.user_id}
                          {m.user_id === me?.username && ' (you)'}
                          {m.joined_at && <div className="hint">Joined {fmtRelative(m.joined_at).toLowerCase()}</div>}
                        </td>
                        <td>
                          {editable ? (
                            <select className="in auto sm" aria-label={`Project role of ${m.user_id}`} value={m.role} onChange={(e) => void changeRole(m.user_id, e.target.value as ProjectRole)}>
                              {choices.map((c) => (
                                <option key={c.role} value={c.role}>
                                  {c.label}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <RoleBadge role={m.role} />
                          )}
                        </td>
                        <td>{tick(r)}</td>
                        <td>{tick(w)}</td>
                        <td>{tick(mg)}</td>
                        <td>
                          {/* Admins never remove themselves here; owners only by an owner. */}
                          {data.can_manage && m.user_id !== me?.username && (m.role !== 'owner' || data.can_grant_owner) && (
                            <button type="button" className="btn bl sm" aria-label={`Remove ${m.user_id}`} onClick={() => setRemoving(m.user_id)}>
                              Remove
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          <p className="hint" style={{ margin: '10px 0 0' }}>A project keeps at least one owner or project manager, and an owned project keeps an owner.</p>
        </section>

        <div className="grid-eq">
          <CampaignsCard data={data} manage={data.can_manage} onChanged={changed} />
          <ProjectTeamsCard data={data} manage={data.can_manage} teams={teams} onChanged={changed} />
        </div>
      </div>

      <aside className="col-side" style={{ flex: '1 1 340px' }}>
        <PolicyCard row={data} onEdit={data.can_manage ? () => setModal('settings') : undefined} />
        <section className="card">
          <h2 data-h="3" style={{ marginBottom: 12 }}>
            Lifecycle
          </h2>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {data.can_archive && (
              <button type="button" className="btn bd outline sm" onClick={() => setModal(data.archived ? 'unarchive' : 'archive')}>
                {data.archived ? 'Unarchive' : 'Archive'}
              </button>
            )}
            {data.can_delete && (
              <button type="button" className="btn bd outline sm" onClick={() => setModal('delete')}>
                Delete project…
              </button>
            )}
          </div>
          <p className="sm muted" style={{ margin: data.can_archive ? '12px 0 0' : 0 }}>
            {data.archived
              ? data.can_delete
                ? 'Deleting needs a project with no memories left.'
                : 'Only an owner deletes an archived project (a project manager when it has no owner).'
              : 'Archive first: an archived project is read-only and can be deleted once it holds no memories.'}
          </p>
        </section>
        <FocusHistory data={data} />
      </aside>

      {modal === 'member' && (
        <MemberForm
          project={data.name}
          current={data.members_list.map((m) => m.user_id)}
          onClose={() => setModal(null)}
          onSaved={() => {
            toast('Members updated.');
            changed();
          }}
        />
      )}
      {modal === 'settings' && <SettingsModal data={data} onClose={() => setModal(null)} onSaved={changed} />}
      {(modal === 'archive' || modal === 'unarchive' || modal === 'delete') && (
        <LifecycleModal
          action={modal}
          project={data}
          onClose={() => setModal(null)}
          onDone={(message) => {
            toast(message);
            if (modal === 'delete') onDeleted?.();
            else changed();
          }}
        />
      )}
      {removing && (
        <ConfirmModal
          title="Remove member?"
          confirmLabel="Remove"
          danger
          onClose={() => setRemoving(null)}
          onConfirm={async () => {
            await projectsApi.removeMember(data.name, removing);
            toast(`${removing} removed from ${data.name}.`);
            changed();
          }}
        >
          <b>{removing}</b> loses read and write access to <b>{data.name}</b> project memories. Their existing memories stay. The change is audited.
        </ConfirmModal>
      )}
    </div>
  );
};

/** /project/{name}: the same panel on its own page, for links. */
export const ProjectSettings: React.FC<{ route: HashRoute }> = ({ route }) => {
  const name = decodeURIComponent(route.path.slice('/project/'.length));
  const teams = useApi(() => teamsApi.list(false), []);
  return (
    <>
      <PageHeader
        title={name}
        crumbs={[{ label: 'Projects & teams', href: buildHash('/projects', { project: name }) }, { label: name }]}
        description="Settings, members and roles, lifecycle, campaigns and teams. Every change is audited."
        actions={
          <a className="btn bs" href={buildHash('/projects', { project: name })}>
            Back to list
          </a>
        }
      />
      <div className="body">
        <ProjectPanel name={name} teams={teams.data?.items ?? []} onDeleted={() => navigate('/projects', undefined, { replace: true })} />
      </div>
    </>
  );
};

/** POST /api/projects: name, description, invite-only and the first members. The creator becomes the owner. */
const ProjectForm: React.FC<{ onClose: () => void; onSaved: (name: string) => void }> = ({ onClose, onSaved }) => {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [inviteOnly, setInviteOnly] = useState(true);
  const [admins, setAdmins] = useState<string[]>([]);
  const [members, setMembers] = useState<string[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const memberIds = members.filter((u) => !admins.includes(u));
  const count = admins.length + memberIds.length;
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await projectsApi.create({
        name: name.trim(),
        description: description.trim() || undefined,
        invite_only: inviteOnly,
        members: [...admins.map((u) => ({ user_id: u, role: 'admin' as const })), ...memberIds.map((u) => ({ user_id: u, role: 'member' as const }))],
      });
      onSaved(name.trim());
      onClose();
    } catch (e2) {
      setErr(errorMessage(e2));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="Create project" onClose={onClose}>
      <form onSubmit={submit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div className="f">
          <label htmlFor="pn">Name</label>
          <input id="pn" className="in" required pattern="[A-Za-z0-9][A-Za-z0-9._\-]*" value={name} onChange={(e) => setName(e.target.value)} placeholder="memoryhub-ui" />
          <span className="hint">Letters, numbers, dots, dashes and underscores. Agents use this as the project ID in .memoryhub.yaml.</span>
        </div>
        <div className="f">
          <label htmlFor="pd">Description</label>
          <input id="pd" className="in" value={description} onChange={(e) => setDescription(e.target.value)} />
        </div>
        <div className="f">
          <label htmlFor="pa">Project managers</label>
          <PeoplePicker id="pa" value={admins} onChange={setAdmins} kinds={['person']} placeholder="Choose who manages members" />
          <span className="hint">You become the project’s owner. Project managers change settings, members and roles.</span>
        </div>
        <div className="f">
          <label htmlFor="pm">Contributors</label>
          <PeoplePicker id="pm" value={members} onChange={setMembers} exclude={admins} excludeNote="already a project manager" placeholder="Choose people and their agents" />
          <span className="hint">Contributors read and write project memories. Add viewers from the project panel.</span>
        </div>
        <label className="swrow">
          <span>
            <b>Invite-only</b>
            <div className="hint">Hidden from users who are not members. Open projects are listed for every user in the tenant, who can join them.</div>
          </span>
          <input type="checkbox" checked={inviteOnly} onChange={(e) => setInviteOnly(e.target.checked)} />
        </label>
        {err && <div className="alert err-a">{err}</div>}
        <div className="modal-actions">
          <button type="submit" className="btn bp" disabled={busy}>
            {count ? `Create with ${count} ${count === 1 ? 'person' : 'people'}` : 'Create project'}
          </button>
          <button type="button" className="btn bg" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </Modal>
  );
};

/** POST /api/projects/{name}/members, one person at a time. Ownership is granted from the roles table. */
const MemberForm: React.FC<{ project: string; current: string[]; onClose: () => void; onSaved: () => void }> = ({ project, current, onClose, onSaved }) => {
  const [people, setPeople] = useState<string[]>([]);
  const [role, setRole] = useState<'member' | 'admin' | 'viewer'>('member');
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const add = async () => {
    setBusy(true);
    setErr(null);
    const failed: string[] = [];
    for (const user_id of people) {
      try {
        await projectsApi.addMember(project, user_id, role);
      } catch (e) {
        failed.push(`${user_id}: ${errorMessage(e)}`);
      }
    }
    setBusy(false);
    if (failed.length) {
      setErr(failed.join(' · '));
      setPeople(people.filter((p) => failed.some((f) => f.startsWith(`${p}:`))));
      if (failed.length < people.length) onSaved();
      return;
    }
    onSaved();
    onClose();
  };
  return (
    <Modal
      title={`Add members to ${project}`}
      onClose={onClose}
      overflowVisible
      actions={
        <>
          <button type="button" className="btn bp" disabled={!people.length || busy} onClick={add}>
            {busy ? 'Adding…' : people.length > 1 ? `Add ${people.length} members` : 'Add member'}
          </button>
          <button type="button" className="btn bg" onClick={onClose}>
            Cancel
          </button>
        </>
      }
    >
      <div className="f">
        <label htmlFor="mu">People and agents</label>
        <PeoplePicker id="mu" value={people} onChange={setPeople} exclude={current} placeholder="Choose who to add" autoFocus />
      </div>
      <div className="f">
        <label htmlFor="mr">Role</label>
        <select id="mr" className="in" value={role} onChange={(e) => setRole(e.target.value as 'member' | 'admin' | 'viewer')}>
          <option value="member">Contributor — reads and writes project memories</option>
          <option value="viewer">Viewer — reads only</option>
          <option value="admin">Project manager — also changes settings, members and roles</option>
        </select>
      </div>
      {err && <div className="alert err-a">{err}</div>}
    </Modal>
  );
};

export default AdminProjects;
