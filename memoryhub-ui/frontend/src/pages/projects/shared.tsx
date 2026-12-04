import React, { useState } from 'react';
import { projectsApi } from '@/api/projects';
import { Modal, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash } from '@/hooks/useHashRoute';
import type { CampaignRow, ProjectDetail, ProjectRole, ProjectRow } from '@/types/projects';
import { errorMessage, fmtInt, fmtRelative } from '@/utils/format';
import { ConfirmModal } from '../common';

/** Labels as GET /api/project-roles names them; used until that answers. */
export const ROLE_LABEL: Record<string, string> = { owner: 'Owner', admin: 'Project manager', member: 'Contributor', viewer: 'Viewer' };
export const MANAGER_ROLES: ProjectRole[] = ['owner', 'admin'];
/** What each role may do, as the backend enforces it: read, write, manage. */
export const RIGHTS: Record<string, [boolean, boolean, boolean]> = {
  owner: [true, true, true],
  admin: [true, true, true],
  member: [true, true, false],
  viewer: [true, false, false],
};
export const LOADING_LABEL: Record<string, string> = { eager: 'Load at session start', on_demand: 'Load when searched', off: 'Do not load' };

/** Role options from the backend, so the UI offers exactly the roles it enforces. */
export const useProjectRoles = () => {
  const roles = useApi(() => projectsApi.roles(), []);
  return roles.data?.items ?? (Object.keys(ROLE_LABEL) as ProjectRole[]).map((role) => ({ role, label: ROLE_LABEL[role] }));
};

export const RoleBadge: React.FC<{ role: string | null | undefined }> = ({ role }) =>
  role ? <span className={`lbl ${MANAGER_ROLES.includes(role as ProjectRole) ? 'blue' : 'g'}`}>{ROLE_LABEL[role] ?? role}</span> : null;

export const owners = (data: ProjectDetail) => data.members_list.filter((m) => m.role === 'owner').map((m) => m.user_id);
export const managers = (data: ProjectDetail) => data.members_list.filter((m) => m.role === 'admin').map((m) => m.user_id);

export const QuotaBar: React.FC<{ row: ProjectRow }> = ({ row }) => {
  if (row.memory_quota === null || row.stats.quota_used === null) return <span className="sm muted">No limit</span>;
  const pct = Math.round(row.stats.quota_used * 100);
  return (
    <span className="quota" title={`${fmtInt(row.memories)} of ${fmtInt(row.memory_quota)} memories`}>
      <span className="bar thin">
        <span style={{ width: `${Math.min(100, pct)}%` }} className={pct >= 90 ? 'hot' : pct >= 75 ? 'warm' : undefined} />
      </span>
      <span className="hint">
        {pct}% of {fmtInt(row.memory_quota)}
      </span>
    </span>
  );
};

const Stat: React.FC<{ label: string; value: string; hint?: string }> = ({ label, value, hint }) => (
  <div title={hint}>
    <div className="sm muted">{label}</div>
    <div className="kpi">{value}</div>
  </div>
);

/** Per-project figures; "written by you" counts only the viewer's own and their agents' writes. */
export const ProjectStatsGrid: React.FC<{ row: ProjectRow }> = ({ row }) => (
  <div className="stat4">
    <Stat label="Memories" value={fmtInt(row.memories)} />
    <Stat label="Written by you" value={fmtInt(row.stats.own_writes)} hint="Current memories you or your agents wrote here" />
    <Stat label="Quota used" value={row.stats.quota_used === null ? 'No limit' : `${Math.round(row.stats.quota_used * 100)}%`} />
    <Stat label="Open contradictions" value={fmtInt(row.stats.open_contradictions)} />
  </div>
);

export const ArchivedNotice: React.FC<{ row: ProjectRow }> = ({ row }) =>
  row.archived ? (
    <div className="alert warn-a" role="status" style={{ marginBottom: 14 }}>
      <div>
        <b>
          Archived{row.archived_at ? ` ${fmtRelative(row.archived_at).toLowerCase()}` : ''}
          {row.archived_by ? ` by ${row.archived_by}` : ''}.
        </b>{' '}
        Read-only: members still read its memories; nobody writes, edits members or changes settings until it is unarchived.
      </div>
    </div>
  ) : null;

export const PolicyCard: React.FC<{ row: ProjectRow; onEdit?: () => void }> = ({ row, onEdit }) => (
  <section className="card">
    <div className="ch">
      <h2 data-h="3">Quota and memory policy</h2>
      {onEdit && (
        <button type="button" className="btn bl sm" onClick={onEdit}>
          Edit
        </button>
      )}
    </div>
    <dl className="kv">
      <dt>Memory quota</dt>
      <dd>{row.memory_quota === null ? 'No limit' : `${fmtInt(row.memory_quota)} memories`}</dd>
      <dt>Agent loading</dt>
      <dd>{row.memory_policy.agent_loading ? LOADING_LABEL[row.memory_policy.agent_loading] : 'Default'}</dd>
      <dt>Default lifetime</dt>
      <dd>{row.memory_policy.default_ttl_days ? `${row.memory_policy.default_ttl_days} days` : 'None'}</dd>
      <dt>Visibility</dt>
      <dd>{row.invite_only ? 'Invite-only' : 'Open to the tenant'}</dd>
    </dl>
    <p className="hint" style={{ margin: '10px 0 0' }}>
      The policy is recorded and shown here; agents apply it once the MCP server reads it.
    </p>
  </section>
);

/** Session focus topics agents declared in the project over 30 days (Valkey, when configured). */
export const FocusHistory: React.FC<{ data: ProjectDetail }> = ({ data }) => {
  const total = (data.focus_history ?? []).reduce((a, f) => a + f.count, 0);
  return (
    <section className="card">
      <div className="ch">
        <h2 data-h="3">Session focus · last 30 days</h2>
        <span className="sm muted">Topics only · no memory text</span>
      </div>
      {!data.focus_available || !data.focus_history?.length ? (
        <p className="sm muted" style={{ margin: 0 }}>
          {data.focus_available ? 'No agent declared a session focus here in the last 30 days.' : 'Focus history is not available on this deployment.'}
        </p>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {data.focus_history.map((f) => {
            const pct = total ? Math.round((f.count / total) * 100) : 0;
            return (
              <div key={f.focus}>
                <div style={{ display: 'flex', justifyContent: 'space-between' }} className="sm">
                  <span>{f.focus}</span>
                  <span>{pct}%</span>
                </div>
                <div className="bar thin">
                  <span style={{ width: `${pct}%` }} />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
};

/** PATCH /api/projects/{name}: only changed fields are sent. */
export const SettingsModal: React.FC<{ data: ProjectDetail; onClose: () => void; onSaved: () => void }> = ({ data, onClose, onSaved }) => {
  const toast = useToast();
  const [description, setDescription] = useState(data.description ?? '');
  const [inviteOnly, setInviteOnly] = useState(data.invite_only);
  const [quota, setQuota] = useState(data.memory_quota === null ? '' : String(data.memory_quota));
  const [loading, setLoading] = useState(data.memory_policy.agent_loading ?? '');
  const [ttl, setTtl] = useState(data.memory_policy.default_ttl_days ? String(data.memory_policy.default_ttl_days) : '');
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    const body: Parameters<typeof projectsApi.update>[1] = {};
    if (description.trim() !== (data.description ?? '')) body.description = description.trim() || null;
    if (inviteOnly !== data.invite_only) body.invite_only = inviteOnly;
    const nextQuota = quota.trim() ? Number(quota) : null;
    if (nextQuota !== data.memory_quota) body.memory_quota = nextQuota;
    const policy = { ...(loading ? { agent_loading: loading as 'eager' } : {}), ...(ttl.trim() ? { default_ttl_days: Number(ttl) } : {}) };
    if (JSON.stringify(policy) !== JSON.stringify(data.memory_policy ?? {})) body.memory_policy = policy;
    try {
      if (Object.keys(body).length) await projectsApi.update(data.name, body);
      toast(Object.keys(body).length ? `${data.name} settings saved.` : 'Nothing changed.');
      onSaved();
      onClose();
    } catch (e2) {
      setErr(errorMessage(e2));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={`${data.name} · settings`} onClose={onClose}>
      <form onSubmit={save} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div className="f">
          <label htmlFor="ps-d">Description</label>
          <input id="ps-d" className="in" value={description} maxLength={4000} onChange={(e) => setDescription(e.target.value)} />
        </div>
        <label className="swrow">
          <span>
            <b>Invite-only</b>
            <div className="hint">Hidden from people who are not members; nobody can join on their own.</div>
          </span>
          <input type="checkbox" checked={inviteOnly} onChange={(e) => setInviteOnly(e.target.checked)} />
        </label>
        <div className="f">
          <label htmlFor="ps-q">Memory quota</label>
          <input id="ps-q" className="in" type="number" min={1} value={quota} placeholder="No limit" onChange={(e) => setQuota(e.target.value)} />
          <span className="hint">Current, undeleted project memories. Leave empty for no limit.</span>
        </div>
        <div className="f">
          <label htmlFor="ps-l">Agent loading</label>
          <select id="ps-l" className="in" value={loading} onChange={(e) => setLoading(e.target.value)}>
            <option value="">Default</option>
            {Object.entries(LOADING_LABEL).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </div>
        <div className="f">
          <label htmlFor="ps-t">Default lifetime (days)</label>
          <input id="ps-t" className="in" type="number" min={1} max={3650} value={ttl} placeholder="None" onChange={(e) => setTtl(e.target.value)} />
        </div>
        {err && <div className="alert err-a">{err}</div>}
        <div className="modal-actions">
          <button type="submit" className="btn bp" disabled={busy}>
            Save settings
          </button>
          <button type="button" className="btn bg" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </Modal>
  );
};

/** Archive, unarchive and delete with the backend's rules spelled out. */
export const LifecycleModal: React.FC<{ action: 'archive' | 'unarchive' | 'delete'; project: ProjectRow; onClose: () => void; onDone: (message: string) => void }> = ({
  action,
  project,
  onClose,
  onDone,
}) => {
  const [typed, setTyped] = useState('');
  if (action !== 'delete')
    return (
      <ConfirmModal
        title={action === 'archive' ? `Archive ${project.name}?` : `Unarchive ${project.name}?`}
        confirmLabel={action === 'archive' ? 'Archive' : 'Unarchive'}
        onClose={onClose}
        onConfirm={async () => {
          if (action === 'archive') await projectsApi.archive(project.name);
          else await projectsApi.unarchive(project.name);
          onDone(action === 'archive' ? `${project.name} archived — read-only.` : `${project.name} is writable again.`);
        }}
      >
        {action === 'archive' ? (
          <>
            <b>{project.name}</b> becomes read-only. Its {fmtInt(project.members)} {project.members === 1 ? 'member keeps' : 'members keep'} reading its {fmtInt(project.memories)}{' '}
            memories; people and agents can no longer write, join, or change members and settings. You can unarchive it later. The change is audited with your name.
          </>
        ) : (
          <>Members of <b>{project.name}</b> can write to it again, and settings and members can change.</>
        )}
      </ConfirmModal>
    );
  return (
    <ConfirmModal
      title={`Delete ${project.name}?`}
      confirmLabel="Delete project"
      danger
      confirmDisabled={typed.trim() !== project.name}
      onClose={onClose}
      onConfirm={async () => {
        await projectsApi.remove(project.name, typed.trim());
        onDone(`${project.name} deleted. The audit log keeps the record.`);
      }}
    >
      <p style={{ margin: '0 0 8px' }}>Deleting removes the project, its memberships, campaign enrollments and team links. It never deletes memories:</p>
      <ul style={{ margin: '0 0 12px', paddingLeft: 20, listStyle: 'disc' }}>
        <li>the project must be archived first;</li>
        <li>it must hold no memories at all, deleted and older versions included — remove them through the memory lifecycle first;</li>
        <li>only an owner deletes it (a project manager, when the project has no owner).</li>
      </ul>
      <p style={{ margin: '0 0 12px' }}>The dashboard cannot undo it. The audit log keeps who deleted it and who archived it.</p>
      <div className="f">
        <label htmlFor="pdel">
          Type <span className="mono">{project.name}</span> to confirm
        </label>
        <input id="pdel" className="in" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} />
      </div>
    </ConfirmModal>
  );
};

/** Campaign enrollment of one project: read-only unless the viewer manages it. */
export const CampaignsCard: React.FC<{ data: ProjectDetail; manage: boolean; onChanged: () => void }> = ({ data, manage, onChanged }) => {
  const toast = useToast();
  const all = useApi(() => (manage ? projectsApi.campaigns() : Promise.resolve({ items: [] as CampaignRow[] })), [manage]);
  const [choice, setChoice] = useState('');
  const enrolled = new Set(data.campaigns.map((c) => c.id));
  const open = (all.data?.items ?? []).filter((c) => c.enrollable && !enrolled.has(c.id));
  const run = async (fn: () => Promise<unknown>, done: string) => {
    try {
      await fn();
      toast(done);
      onChanged();
    } catch (e) {
      toast(errorMessage(e), 'err');
    }
  };
  return (
    <section className="card">
      <div className="ch">
        <h2 data-h="3">Campaigns</h2>
        {!manage && <span className="sm muted">Read only</span>}
      </div>
      {data.campaigns.length === 0 && <p className="sm muted" style={{ margin: 0 }}>This project is not part of a campaign.</p>}
      {data.campaigns.map((c) => (
        <div key={c.id} className="evrow" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
          <span className="sm">{c.name}</span>
          <span style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <span className={`lbl ${c.status === 'active' ? 'grn' : 'g'}`}>{c.status}</span>
            {manage && (
              <button type="button" className="btn bl sm" onClick={() => run(() => projectsApi.leaveCampaign(data.name, c.id), `${data.name} left ${c.name}.`)}>
                Leave
              </button>
            )}
          </span>
        </div>
      ))}
      {manage && (
        <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
          <label className="vh" htmlFor="enroll">
            Campaign to enroll in
          </label>
          <select id="enroll" className="in" value={choice} onChange={(e) => setChoice(e.target.value)} disabled={!open.length}>
            <option value="">{open.length ? 'Choose an active campaign' : 'No other active campaign'}</option>
            {open.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn bs sm"
            disabled={!choice}
            onClick={() => {
              const name = open.find((c) => c.id === choice)?.name ?? 'the campaign';
              setChoice('');
              void run(() => projectsApi.enroll(data.name, choice), `${data.name} enrolled in ${name}.`);
            }}
          >
            Enroll
          </button>
        </div>
      )}
    </section>
  );
};

/** Teams that work on the project. A link records the relationship and grants nobody access. */
export const ProjectTeamsCard: React.FC<{ data: ProjectDetail; manage: boolean; teams: { id: string; name: string }[]; onChanged: () => void }> = ({
  data,
  manage,
  teams,
  onChanged,
}) => {
  const toast = useToast();
  const [choice, setChoice] = useState('');
  const linked = new Set(data.teams.map((t) => t.id));
  const free = teams.filter((t) => !linked.has(t.id));
  const run = async (fn: () => Promise<unknown>, done: string) => {
    try {
      await fn();
      toast(done);
      onChanged();
    } catch (e) {
      toast(errorMessage(e), 'err');
    }
  };
  return (
    <section className="card">
      <div className="ch">
        <h2 data-h="3">Teams</h2>
        {!manage && <span className="sm muted">Read only</span>}
      </div>
      {data.teams.length === 0 && <p className="sm muted" style={{ margin: 0 }}>No team is linked to this project.</p>}
      {data.teams.map((t) => (
        <div key={t.id} className="evrow" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
          <a className="sm" href={buildHash('/projects', { kind: 'teams', team: t.id })}>
            {t.name}
          </a>
          {manage && (
            <button type="button" className="btn bl sm" aria-label={`Unlink ${t.name}`} onClick={() => run(() => projectsApi.unlinkTeam(data.name, t.id), `${t.name} unlinked from ${data.name}.`)}>
              Unlink
            </button>
          )}
        </div>
      ))}
      {manage && (
        <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
          <label className="vh" htmlFor="link-team">
            Team to link
          </label>
          <select id="link-team" className="in" value={choice} onChange={(e) => setChoice(e.target.value)} disabled={!free.length}>
            <option value="">{free.length ? 'Choose a team' : 'No other team'}</option>
            {free.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn bs sm"
            disabled={!choice}
            onClick={() => {
              const name = free.find((t) => t.id === choice)?.name ?? 'The team';
              setChoice('');
              void run(() => projectsApi.linkTeam(data.name, choice), `${name} now works on ${data.name}.`);
            }}
          >
            Link team
          </button>
        </div>
      )}
      <p className="hint" style={{ margin: '10px 0 0' }}>
        A link shows which teams work on the project. It grants no access: project access comes only from membership.
      </p>
    </section>
  );
};
