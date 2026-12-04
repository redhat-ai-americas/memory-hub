import React, { useState } from 'react';
import { teamsApi } from '@/api/projects';
import { useApp } from '@/components/Shell';
import { PeoplePicker } from '@/components/PeoplePicker';
import { ErrorState, Modal, SkLines, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash } from '@/hooks/useHashRoute';
import type { TeamDetail, TeamRow } from '@/types/projects';
import { avatarColor, errorMessage, fmtRelative, initials } from '@/utils/format';
import { ConfirmModal } from '../common';

/** Teams list: name, people, linked projects and the viewer's role. */
export const TeamsTable: React.FC<{ teams: TeamRow[]; active: string | null; onSelect: (id: string) => void }> = ({ teams, active, onSelect }) => (
  <div className="scroll">
    <table className="tbl" style={{ minWidth: 640 }}>
      <thead>
        <tr>
          <th>Team</th>
          <th>People</th>
          <th>Projects</th>
          <th>Your role</th>
        </tr>
      </thead>
      <tbody>
        {teams.map((t) => (
          <tr key={t.id} className={`clickable ${t.id === active ? 'is-sel' : ''}`} onClick={() => onSelect(t.id)}>
            <td>
              <span className="b6">{t.name}</span>
              {t.invite_only && <span className="lbl g" style={{ marginLeft: 6 }}>invite-only</span>}
              <div className="sm muted">{t.description || '—'}</div>
            </td>
            <td>{t.members}</td>
            <td>
              <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                {t.projects.length ? t.projects.map((p) => <span className="lbl s-project" key={p}>{p}</span>) : <span className="sm muted">No projects</span>}
              </div>
            </td>
            <td>{t.my_role ? <span className={`lbl ${t.my_role === 'lead' ? 'blue' : 'g'}`}>{t.my_role === 'lead' ? 'Lead' : 'Member'}</span> : <span className="sm muted">—</span>}</td>
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

/** One team: people and linked projects. Leads manage it; anyone joins an open team or leaves one. */
export const TeamPanel: React.FC<{ id: string; onChanged: () => void; onDeleted: () => void }> = ({ id, onChanged, onDeleted }) => {
  const toast = useToast();
  const { me } = useApp();
  const { data, error, loading, reload } = useApi<TeamDetail>(() => teamsApi.get(id), [id]);
  const [modal, setModal] = useState<null | 'member' | 'edit' | 'delete'>(null);
  const [typed, setTyped] = useState('');
  if (error && !data)
    return (
      <div className="card">
        <ErrorState error={error} onRetry={reload} compact />
      </div>
    );
  if (loading && !data)
    return (
      <div className="card">
        <SkLines lines={6} />
      </div>
    );
  if (!data) return null;
  const changed = () => {
    reload();
    onChanged();
  };
  const run = async (fn: () => Promise<unknown>, done: string, after = changed) => {
    try {
      await fn();
      toast(done);
      after();
    } catch (e) {
      toast(errorMessage(e), 'err');
    }
  };
  const self = me?.username;
  return (
    <div className="card">
      <div className="ch">
        <div>
          <span className="lbl pur">Team</span>
          <h2 data-h="3" style={{ fontSize: 20, marginTop: 8 }}>
            {data.name}
          </h2>
        </div>
        <span style={{ display: 'flex', gap: 8 }}>
          {data.can_join && (
            <button type="button" className="btn bp sm" onClick={() => run(() => teamsApi.join(data.id), `You joined ${data.name}.`)}>
              Join team
            </button>
          )}
          {data.my_role && self && (
            <button type="button" className="btn bl sm" onClick={() => run(() => teamsApi.removeMember(data.id, self), `You left ${data.name}.`)}>
              Leave team
            </button>
          )}
          {data.can_manage && (
            <button type="button" className="btn bg sm" onClick={() => setModal('edit')}>
              Edit
            </button>
          )}
        </span>
      </div>
      <p className="sm muted" style={{ margin: '0 0 14px' }}>
        {data.description ? `${data.description}. ` : ''}
        {data.invite_only ? 'Invite-only: a lead adds people.' : 'Open: anyone in the tenant can join.'} Created {fmtRelative(data.created_at).toLowerCase()}.
      </p>

      <b className="sm">Works on</b>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', margin: '8px 0 6px' }}>
        {data.projects.length === 0 && <span className="sm muted">No linked project you can see.</span>}
        {data.projects.map((p) => (
          <a key={p} className="lbl s-project link-plain" href={buildHash('/projects', { project: p })}>
            {p}
          </a>
        ))}
      </div>
      <p className="hint" style={{ margin: '0 0 16px' }}>
        A project manager links the team to a project. The link grants no access; project access comes only from membership.
      </p>

      <div className="ch" style={{ marginBottom: 10 }}>
        <b className="sm">People · {data.members_list.length}</b>
        {data.can_manage && (
          <button type="button" className="btn bl sm" onClick={() => setModal('member')}>
            + Add person
          </button>
        )}
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10, fontSize: 14 }}>
        {data.members_list.map((m) => (
          <div key={m.user_id} style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <span className="mav" style={{ background: avatarColor(m.user_id) }}>
              {initials(m.user_id)}
            </span>
            <span style={{ flex: 1 }}>
              {m.user_id}
              {m.user_id === self && <span className="sm muted"> (you)</span>}
            </span>
            <span className={`lbl ${m.role === 'lead' ? 'blue' : 'g'}`}>{m.role === 'lead' ? 'Lead' : 'Member'}</span>
            {data.can_manage && (
              <button
                type="button"
                className="btn bl sm"
                onClick={() =>
                  run(
                    () => teamsApi.setRole(data.id, m.user_id, m.role === 'lead' ? 'member' : 'lead'),
                    m.role === 'lead' ? `${m.user_id} is now a member of ${data.name}.` : `${m.user_id} now leads ${data.name}.`,
                  )
                }
              >
                {m.role === 'lead' ? 'Make member' : 'Make lead'}
              </button>
            )}
            {data.can_manage && m.user_id !== self && (
              <button type="button" className="btn bl sm" aria-label={`Remove ${m.user_id}`} style={{ padding: '2px 6px' }} onClick={() => run(() => teamsApi.removeMember(data.id, m.user_id), `${m.user_id} removed from ${data.name}.`)}>
                ✕
              </button>
            )}
          </div>
        ))}
      </div>
      <p className="hint" style={{ margin: '14px 0 0' }}>A team always keeps at least one lead.</p>
      {data.can_manage && (
        <button type="button" className="btn bl danger sm" style={{ marginTop: 10 }} onClick={() => setModal('delete')}>
          Delete team…
        </button>
      )}

      {modal === 'member' && (
        <PersonModal
          title={`Add a person to ${data.name}`}
          exclude={data.members_list.map((m) => m.user_id)}
          onClose={() => setModal(null)}
          onPick={(user, asLead) => {
            setModal(null);
            void run(() => teamsApi.addMember(data.id, user, asLead ? 'lead' : 'member'), `${user} added to ${data.name}.`);
          }}
        />
      )}
      {modal === 'edit' && <TeamForm existing={data} onClose={() => setModal(null)} onSaved={() => changed()} />}
      {modal === 'delete' && (
        <ConfirmModal
          title={`Delete ${data.name}?`}
          confirmLabel="Delete team"
          danger
          confirmDisabled={typed.trim() !== data.name}
          onClose={() => {
            setModal(null);
            setTyped('');
          }}
          onConfirm={async () => {
            await teamsApi.remove(data.id, typed.trim());
            toast(`${data.name} deleted.`);
            onDeleted();
          }}
        >
          <p style={{ margin: '0 0 12px' }}>The team and its links to {data.projects.join(', ') || 'projects'} are removed. Project memberships are not touched. The change is audited.</p>
          <div className="f">
            <label htmlFor="tdel">
              Type <span className="mono">{data.name}</span> to confirm
            </label>
            <input id="tdel" className="in" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} />
          </div>
        </ConfirmModal>
      )}
    </div>
  );
};

export const TeamForm: React.FC<{ existing?: TeamRow; onClose: () => void; onSaved: (id: string) => void }> = ({ existing, onClose, onSaved }) => {
  const toast = useToast();
  const [name, setName] = useState(existing?.name ?? '');
  const [description, setDescription] = useState(existing?.description ?? '');
  const [inviteOnly, setInviteOnly] = useState(existing?.invite_only ?? false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    setErr(null);
    try {
      if (existing) {
        await teamsApi.update(existing.id, { name: name.trim(), description: description.trim() || null, invite_only: inviteOnly });
        toast('Team updated.');
        onSaved(existing.id);
      } else {
        const res = await teamsApi.create({ name: name.trim(), description: description.trim() || undefined, invite_only: inviteOnly });
        toast(`Team ${res.name} created. You lead it.`);
        onSaved(res.id);
      }
      onClose();
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      title={existing ? `Edit ${existing.name}` : 'Create team'}
      onClose={onClose}
      actions={
        <>
          <button type="button" className="btn bp" disabled={busy || !name.trim()} onClick={save}>
            {existing ? 'Save' : 'Create team'}
          </button>
          <button type="button" className="btn bg" onClick={onClose}>
            Cancel
          </button>
        </>
      }
    >
      <div className="f">
        <label htmlFor="tn">Team name</label>
        <input id="tn" className="in" value={name} maxLength={255} onChange={(e) => setName(e.target.value)} placeholder="Platform SRE" />
      </div>
      <div className="f">
        <label htmlFor="td">Description (optional)</label>
        <input id="td" className="in" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Runs the OpenShift AI clusters" />
      </div>
      <label className="swrow">
        <span>
          <b>Invite-only</b>
          <div className="hint">Hidden from people outside it; only a lead adds people.</div>
        </span>
        <input type="checkbox" checked={inviteOnly} onChange={(e) => setInviteOnly(e.target.checked)} />
      </label>
      {!existing && <span className="hint">You become the team’s first lead. Link it to projects from each project’s page.</span>}
      {err && <div className="alert err-a">{err}</div>}
    </Modal>
  );
};

const PersonModal: React.FC<{ title: string; exclude: string[]; onClose: () => void; onPick: (user: string, asLead: boolean) => void }> = ({ title, exclude, onClose, onPick }) => {
  const [user, setUser] = useState<string[]>([]);
  const [lead, setLead] = useState(false);
  return (
    <Modal
      title={title}
      onClose={onClose}
      actions={
        <>
          <button type="button" className="btn bp" disabled={!user.length} onClick={() => onPick(user[0], lead)}>
            Add
          </button>
          <button type="button" className="btn bg" onClick={onClose}>
            Cancel
          </button>
        </>
      }
    >
      <div className="f">
        <label htmlFor="pu">Person</label>
        <PeoplePicker id="pu" value={user} onChange={setUser} multiple={false} exclude={exclude} excludeNote="already on the team" kinds={['person']} placeholder="Choose a person" autoFocus />
      </div>
      <label className="tg" style={{ alignSelf: 'flex-start' }}>
        <input type="checkbox" checked={lead} onChange={(e) => setLead(e.target.checked)} /> Team lead (manages the team)
      </label>
    </Modal>
  );
};
