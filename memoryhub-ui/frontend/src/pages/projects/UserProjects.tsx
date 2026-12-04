import React, { useState } from 'react';
import { projectsApi, teamsApi } from '@/api/projects';
import { PageHeader, Tabs, useApp } from '@/components/Shell';
import { Empty, ErrorState, SkLines, useToast } from '@/components/ui';
import { useApi } from '@/hooks/useApi';
import { buildHash, navigate, type HashRoute } from '@/hooks/useHashRoute';
import type { CampaignRow, ProjectDetail, ProjectRow } from '@/types/projects';
import { errorMessage, fmtInt, fmtRelative } from '@/utils/format';
import { ConfirmModal } from '../common';
import { ArchivedNotice, CampaignsCard, FocusHistory, owners, PolicyCard, ProjectStatsGrid, ProjectTeamsCard, RIGHTS, ROLE_LABEL, RoleBadge } from './shared';
import { TeamPanel } from './teams';

type Kind = 'projects' | 'teams' | 'campaigns';

const projectSub = (p: ProjectRow) =>
  `${p.my_role ? ROLE_LABEL[p.my_role] ?? p.my_role : 'Open project'} · ${fmtInt(p.members)} members · ${fmtInt(p.memories)} memories${p.archived ? ' · archived' : ''}`;

/**
 * Projects & teams for a user: projects they belong to or may join, their own
 * and open teams, and campaigns their projects take part in. Roles are what
 * the backend enforces; managing projects stays with platform admins.
 */
const UserProjects: React.FC<{ route: HashRoute }> = ({ route }) => {
  const raw = route.params.get('kind');
  const kind: Kind = raw === 'teams' || raw === 'campaigns' ? raw : 'projects';
  const projects = useApi(() => projectsApi.list(false), []);
  const teams = useApi(() => teamsApi.list(false), []);
  const campaigns = useApi(() => projectsApi.campaigns(), []);
  // Your own projects and teams first, then the open ones you may join.
  const rows = [...(projects.data?.items ?? [])].sort((a, b) => Number(!a.my_role) - Number(!b.my_role));
  const teamRows = [...(teams.data?.items ?? [])].sort((a, b) => Number(!a.my_role) - Number(!b.my_role));
  const campaignRows = campaigns.data?.items ?? [];

  const setParam = (changes: Record<string, string | undefined>) => {
    const next = new URLSearchParams(route.params);
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    navigate('/projects', next, { replace: true });
  };
  const selProject = rows.find((p) => p.name === route.params.get('project')) ?? rows[0] ?? null;
  const selTeam = teamRows.find((t) => t.id === route.params.get('team')) ?? teamRows[0] ?? null;
  const selCampaign = campaignRows.find((c) => c.id === route.params.get('campaign')) ?? campaignRows[0] ?? null;
  const reloadAll = () => {
    projects.reload();
    teams.reload();
    campaigns.reload();
  };

  return (
    <>
      <PageHeader
        title="Projects & teams"
        description="Projects you belong to or may join, your teams and open teams, and the campaigns your projects take part in. What you can do in each is your role there."
        actions={<a className="btn bs" href={buildHash('/review', { kind: 'project_access', new: '1' })}>Request to join…</a>}
        tabs={
          <Tabs
            label="Kind"
            value={kind}
            onChange={(k) => navigate('/projects', k === 'projects' ? undefined : { kind: k }, { replace: true })}
            tabs={[
              { value: 'projects', label: 'Projects', count: projects.data ? rows.length : null },
              { value: 'teams', label: 'Teams', count: teams.data ? teamRows.length : null },
              { value: 'campaigns', label: 'Campaigns', count: campaigns.data ? campaignRows.length : null },
            ]}
          />
        }
      />
      <div className="body">
        {kind === 'projects' ? (
          <Split
            state={projects}
            empty={rows.length === 0}
            emptyTitle="You are not in any project yet"
            emptyText="Platform admins create projects and add their members. Open projects appear here for you to join."
            list={rows.map((p) => ({ key: p.name, title: p.name, sub: projectSub(p), on: p.name === selProject?.name, go: () => setParam({ project: p.name }) }))}
            detail={selProject ? <ProjectView key={selProject.name} row={selProject} teams={teamRows} onChanged={reloadAll} onLeft={() => { setParam({ project: undefined }); reloadAll(); }} /> : null}
          />
        ) : kind === 'teams' ? (
          <Split
            state={teams}
            empty={teamRows.length === 0}
            emptyTitle="No teams to show"
            emptyText="Teams are groups of people set up by a platform admin. Open teams appear here for you to join."
            list={teamRows.map((t) => ({
              key: t.id,
              title: t.name,
              sub: `${t.my_role === 'lead' ? 'Lead' : t.my_role ? 'Member' : 'Open team'} · ${t.members} people · ${t.projects.length} projects`,
              on: t.id === selTeam?.id,
              go: () => setParam({ team: t.id }),
            }))}
            detail={selTeam ? <TeamPanel key={selTeam.id} id={selTeam.id} onChanged={teams.reload} onDeleted={() => { setParam({ team: undefined }); teams.reload(); }} /> : null}
          />
        ) : (
          <Split
            state={campaigns}
            empty={campaignRows.length === 0}
            emptyTitle="No campaigns to show"
            emptyText="Campaigns group projects under one policy and memory lifetime for a bounded initiative."
            list={campaignRows.map((c) => ({
              key: c.id,
              title: c.name,
              sub: `${c.status} · ${c.projects.length} projects${c.my_projects.length ? ` · ${c.my_projects.length} yours` : ''}`,
              on: c.id === selCampaign?.id,
              go: () => setParam({ campaign: c.id }),
            }))}
            detail={selCampaign ? <CampaignView campaign={selCampaign} /> : null}
          />
        )}
      </div>
    </>
  );
};

/** A narrow list on the left, the selected record on the right. */
const Split: React.FC<{
  state: { loading: boolean; error: Error | null; data: unknown; reload: () => void };
  empty: boolean;
  emptyTitle: string;
  emptyText: string;
  list: { key: string; title: string; sub: string; on: boolean; go: () => void }[];
  detail: React.ReactNode;
}> = ({ state, empty, emptyTitle, emptyText, list, detail }) => {
  if (state.error && !state.data)
    return (
      <div className="card">
        <ErrorState error={state.error} onRetry={state.reload} />
      </div>
    );
  if (state.loading && !state.data)
    return (
      <div className="card">
        <SkLines lines={6} />
      </div>
    );
  if (empty)
    return (
      <div className="card">
        <Empty title={emptyTitle}>{emptyText}</Empty>
      </div>
    );
  return (
    <div className="row-wrap">
      <nav className="card plist" aria-label="Records">
        {list.map((i) => (
          <button key={i.key} type="button" className={i.on ? 'on' : ''} aria-current={i.on ? 'true' : undefined} onClick={i.go}>
            <span className="b6">{i.title}</span>
            <span className="hint">{i.sub}</span>
          </button>
        ))}
      </nav>
      <div className="col-main" style={{ flex: '999 1 620px' }}>
        {detail}
      </div>
    </div>
  );
};

const ProjectView: React.FC<{ row: ProjectRow; teams: { id: string; name: string }[]; onChanged: () => void; onLeft: () => void }> = ({ row, teams, onChanged, onLeft }) => {
  const toast = useToast();
  const { me } = useApp();
  const { data, error, loading, reload } = useApi<ProjectDetail>(() => projectsApi.get(row.name), [row.name]);
  const [leaving, setLeaving] = useState(false);
  if (error && !data)
    return (
      <div className="card">
        <ErrorState error={error} onRetry={reload} compact />
      </div>
    );
  if (loading && !data)
    return (
      <div className="card">
        <SkLines lines={10} />
      </div>
    );
  if (!data) return null;
  const projectOwners = owners(data);
  const [read, write, manage] = data.my_role ? RIGHTS[data.my_role] ?? [true, false, false] : [!data.invite_only, false, false];
  const join = async () => {
    try {
      await projectsApi.join(data.name);
      toast(`You joined ${data.name} as a contributor.`);
      reload();
      onChanged();
    } catch (e) {
      toast(errorMessage(e), 'err');
    }
  };

  return (
    <>
      <section className="card">
        <div className="ch" style={{ alignItems: 'flex-start' }}>
          <div>
            <h2 className="card-title">{data.name}</h2>
            <div className="sm muted">
              {projectOwners.length ? `Owner ${projectOwners.join(', ')}` : `Created by ${data.created_by}`}
              {data.last_write && ` · last write ${fmtRelative(data.last_write).toLowerCase()}`}
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
            {data.my_role ? <span className="lbl blue lg">Your role: {data.my_role_label ?? ROLE_LABEL[data.my_role]}</span> : <span className="lbl g lg">Open project</span>}
            {data.can_join && (
              <button type="button" className="btn bp sm" onClick={join}>
                Join project
              </button>
            )}
            <a className="btn bs sm" href={buildHash('/memories', { project: data.name })}>
              Browse memories
            </a>
          </div>
        </div>
        <ArchivedNotice row={data} />
        {data.description && <p className="sm muted" style={{ margin: '0 0 12px' }}>{data.description}</p>}
        <ProjectStatsGrid row={data} />
        <p className="hint" style={{ margin: '12px 0 0' }}>
          In this project you {read ? 'read' : 'cannot read'} memories, {write ? 'write them' : 'cannot write'}
          {manage ? ', and could manage it from the admin console' : ''}.
          {data.my_role === 'viewer' && ' Viewers read only; ask a project manager for the contributor role to write.'}
        </p>
      </section>

      <div className="grid-eq">
        <section className="card">
          <div className="ch">
            <h2 data-h="3">Members</h2>
            <span className="sm muted">Read only</span>
          </div>
          {data.members_list.length === 0 ? (
            <p className="sm muted">{data.my_role ? 'No members yet.' : 'Only members see who else is in the project.'}</p>
          ) : (
            data.members_list.map((m) => (
              <div key={m.user_id} className="evrow" style={{ justifyContent: 'space-between' }}>
                <span className="sm">
                  {m.user_id}
                  {m.user_id === me?.username && ' (you)'}
                </span>
                <RoleBadge role={m.role} />
              </div>
            ))
          )}
        </section>
        <PolicyCard row={data} />
      </div>

      <div className="grid-eq">
        <CampaignsCard data={data} manage={false} onChanged={reload} />
        <ProjectTeamsCard data={data} manage={false} teams={teams} onChanged={reload} />
      </div>

      <FocusHistory data={data} />

      {data.my_role && (
        <section className="card">
          <div className="ch">
            <h2 data-h="3">Membership</h2>
          </div>
          <p className="sm muted" style={{ margin: 0 }}>
            Platform admins who manage this project add members and change roles. Leaving removes only your own membership: agents added to the project separately stay
            members until a project manager removes them.
          </p>
          <button type="button" className="btn bl" style={{ marginTop: 6, paddingLeft: 0 }} onClick={() => setLeaving(true)}>
            Leave project…
          </button>
        </section>
      )}

      {leaving && me && (
        <ConfirmModal
          title={`Leave ${data.name}?`}
          confirmLabel="Leave project"
          danger
          onClose={() => setLeaving(false)}
          onConfirm={async () => {
            await projectsApi.removeMember(data.name, me.username);
            toast(`You left ${data.name}.`);
            onLeft();
          }}
        >
          You lose read and write access to <b>{data.name}</b> project memories. Memories you wrote stay in the project.
          {data.invite_only ? ' A project manager can add you again.' : ' You can join again while it is open.'}
        </ConfirmModal>
      )}
    </>
  );
};

const CampaignView: React.FC<{ campaign: CampaignRow }> = ({ campaign }) => (
  <>
    <section className="card">
      <div className="ch" style={{ alignItems: 'flex-start' }}>
        <div>
          <h2 className="card-title">{campaign.name}</h2>
          <div className="sm muted">{campaign.description || 'No description'}</div>
        </div>
        <span className={`lbl ${campaign.status === 'active' ? 'grn' : 'g'}`}>{campaign.status}</span>
      </div>
      <dl className="kv">
        <dt>Enrolled projects you can see</dt>
        <dd>{fmtInt(campaign.projects.length)}</dd>
        <dt>Default lifetime</dt>
        <dd>{campaign.default_ttl_days ? `${campaign.default_ttl_days} days` : 'None'}</dd>
      </dl>
    </section>
    <section className="card">
      <div className="ch">
        <h2 data-h="3">Enrolled projects</h2>
        <span className="sm muted">A project manager enrolls a project</span>
      </div>
      {campaign.projects.length === 0 && <p className="sm muted" style={{ margin: 0 }}>None of the enrolled projects is visible to you.</p>}
      {campaign.projects.map((p) => (
        <div key={p} className="evrow" style={{ justifyContent: 'space-between' }}>
          <a className="sm" href={buildHash('/projects', { project: p })}>
            {p}
          </a>
          {campaign.my_projects.includes(p) && <span className="lbl blue">Your project</span>}
        </div>
      ))}
    </section>
  </>
);

export default UserProjects;
