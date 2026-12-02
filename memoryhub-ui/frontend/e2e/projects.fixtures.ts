/**
 * Projects & teams (#720, #728) mock, shaped like the PR #752 routes in
 * memoryhub-ui/backend/src/human_adapters.py and projects_teams_adapter.py.
 * It keeps state for one page, so a flow sees its own changes, and it
 * enforces the backend rules a page depends on (archive is read-only, the
 * last owner and lead stay, delete needs an archived empty project).
 */

import { reply, type BffFixture, type Role } from './fixtures';

type ProjectRole = 'owner' | 'admin' | 'member' | 'viewer';
type MockReply = { status: number; body: unknown };

const now = '2026-11-18T12:00:00.000Z';
const LABEL: Record<ProjectRole, string> = { owner: 'Owner', admin: 'Project manager', member: 'Contributor', viewer: 'Viewer' };
const MANAGERS: ProjectRole[] = ['owner', 'admin'];

export const teamIds = { navigators: 'aaaa0000-0000-4000-8000-000000000001', skunkworks: 'aaaa0000-0000-4000-8000-000000000002' };
export const campaignIds = { spring: 'cccc0000-0000-4000-8000-000000000001', old: 'cccc0000-0000-4000-8000-000000000002' };

interface ProjectState {
  name: string;
  description: string | null;
  invite_only: boolean;
  created_by: string;
  memories: number;
  members: Record<string, ProjectRole>;
  memory_quota: number | null;
  memory_policy: Record<string, unknown>;
  archived_at: string | null;
  archived_by: string | null;
  campaigns: string[];
  teams: string[];
  own_writes: number;
  open_contradictions: number;
}

interface TeamState {
  id: string;
  name: string;
  description: string | null;
  invite_only: boolean;
  members: Record<string, 'lead' | 'member'>;
}

const error = (status: number, detail: string): MockReply => ({ status, body: { detail } });
const ok = (body: unknown = { ok: true }): MockReply => ({ status: 200, body });

export function createProjectsMock(role: Role) {
  const viewer = role === 'admin' ? 'dosei' : 'mchen';
  const isAdmin = role === 'admin';
  const projects: Record<string, ProjectState> = {
    'atlas-planner': {
      name: 'atlas-planner', description: 'Motion planning for the Atlas arm', invite_only: true, created_by: 'dosei', memories: 640,
      members: { dosei: 'owner', priya: 'admin', mchen: 'member', 'claude-code-mchen': 'member', vera: 'viewer' },
      memory_quota: 800, memory_policy: { agent_loading: 'eager' }, archived_at: null, archived_by: null,
      campaigns: [campaignIds.spring], teams: [teamIds.navigators], own_writes: 42, open_contradictions: 2,
    },
    lantern: {
      name: 'lantern', description: 'Open docs project', invite_only: false, created_by: 'priya', memories: 12,
      members: { priya: 'admin' }, memory_quota: null, memory_policy: {}, archived_at: null, archived_by: null,
      campaigns: [], teams: [], own_writes: 0, open_contradictions: 0,
    },
    vault: {
      name: 'vault', description: 'Security reviews', invite_only: true, created_by: 'priya', memories: 30,
      members: { priya: 'owner', dosei: 'admin' }, memory_quota: null, memory_policy: {}, archived_at: null, archived_by: null,
      campaigns: [], teams: [], own_writes: 0, open_contradictions: 0,
    },
    'old-archive': {
      name: 'old-archive', description: 'Retired experiment', invite_only: true, created_by: 'dosei', memories: 0,
      members: { dosei: 'owner', mchen: 'member' }, memory_quota: null, memory_policy: {}, archived_at: now, archived_by: 'dosei',
      campaigns: [], teams: [], own_writes: 0, open_contradictions: 0,
    },
  };
  const teams: Record<string, TeamState> = {
    [teamIds.navigators]: { id: teamIds.navigators, name: 'navigators', description: 'Planning crew', invite_only: false, members: { dosei: 'lead', mchen: 'member' } },
    [teamIds.skunkworks]: { id: teamIds.skunkworks, name: 'skunkworks', description: null, invite_only: true, members: { dosei: 'lead' } },
  };
  const campaigns = [
    { id: campaignIds.spring, name: 'spring-cleanup', description: 'Tidy stale memories', status: 'active', default_ttl_days: 90 },
    { id: campaignIds.old, name: 'autumn-2025', description: null, status: 'completed', default_ttl_days: null },
  ];

  const visible = (p: ProjectState) => isAdmin || !p.invite_only || p.members[viewer] !== undefined;
  const myRole = (p: ProjectState) => p.members[viewer] ?? null;
  const manages = (p: ProjectState) => isAdmin && MANAGERS.includes(myRole(p) as ProjectRole);
  const owns = (p: ProjectState) => isAdmin && myRole(p) === 'owner';
  const count = (p: ProjectState, r: ProjectRole) => Object.values(p.members).filter((x) => x === r).length;
  const managerCount = (p: ProjectState) => count(p, 'owner') + count(p, 'admin');

  const row = (p: ProjectState) => {
    const role = myRole(p);
    return {
      name: p.name, description: p.description, invite_only: p.invite_only, created_at: now, created_by: p.created_by,
      memories: p.memories, last_write: p.memories ? now : null, members: Object.keys(p.members).length,
      campaigns: campaigns.filter((c) => p.campaigns.includes(c.id)).map((c) => ({ id: c.id, name: c.name, status: c.status })),
      my_role: role, my_role_label: role ? LABEL[role] : null,
      owner: Object.keys(p.members).filter((name) => p.members[name] === 'owner')[0] ?? null,
      owners: Object.keys(p.members).filter((name) => p.members[name] === 'owner').sort(),
      archived: p.archived_at !== null, archived_at: p.archived_at, archived_by: p.archived_by,
      memory_quota: p.memory_quota, memory_policy: p.memory_policy,
      teams: p.teams.map((id) => ({ id, name: teams[id].name })),
      can_write: role !== null && role !== 'viewer' && p.archived_at === null,
      can_join: role === null && !p.invite_only && p.archived_at === null,
      stats: {
        own_writes: p.own_writes,
        quota_used: p.memory_quota ? Math.round((p.memories / p.memory_quota) * 10000) / 10000 : null,
        open_contradictions: p.open_contradictions,
        agent_loading: (p.memory_policy.agent_loading as string) ?? null,
      },
    };
  };
  const detail = (p: ProjectState) => ({
    ...row(p),
    can_manage: manages(p) && p.archived_at === null,
    can_archive: manages(p),
    can_grant_owner: owns(p),
    can_delete: manages(p) && p.archived_at !== null && (owns(p) || count(p, 'owner') === 0),
    members_list: myRole(p) || isAdmin ? Object.entries(p.members).map(([user_id, r]) => ({ user_id, role: r, joined_at: now })) : [],
    focus_history: [{ focus: 'release', count: 3 }],
    focus_available: true,
  });
  const teamVisible = (t: TeamState) => isAdmin || !t.invite_only || t.members[viewer] !== undefined;
  const teamRow = (t: TeamState) => ({
    id: t.id, name: t.name, description: t.description, invite_only: t.invite_only, created_at: now,
    members: Object.keys(t.members).length, my_role: t.members[viewer] ?? null,
    projects: Object.values(projects).filter((p) => p.teams.includes(t.id) && visible(p)).map((p) => p.name),
    can_join: t.members[viewer] === undefined && !t.invite_only, can_manage: t.members[viewer] === 'lead',
  });
  const view = (p: ProjectState) => ({
    name: p.name, description: p.description, invite_only: p.invite_only, memory_quota: p.memory_quota, memory_policy: p.memory_policy,
    archived: p.archived_at !== null, archived_at: p.archived_at, archived_by: p.archived_by,
  });

  const manageOrFail = (p: ProjectState, { archivedOk = false } = {}): MockReply | null => {
    if (!manages(p)) return error(403, 'Project management forbidden');
    if (p.archived_at && !archivedOk) return error(409, `Project '${p.name}' is archived and read-only`);
    return null;
  };

  /** Answer one call, or undefined when the path is not a Projects & teams route. */
  function handle(method: string, path: string, raw: unknown): MockReply | undefined {
    const body = (raw ?? {}) as Record<string, unknown>;
    if (path === '/api/project-roles') return ok({ items: (Object.keys(LABEL) as ProjectRole[]).map((r) => ({ role: r, label: LABEL[r] })) });
    if (path === '/api/campaigns' && method === 'POST') {
      if (!isAdmin) return error(403, 'Project management forbidden');
      const name = String(body.name).trim();
      if (campaigns.some((campaign) => campaign.name === name)) return error(409, 'Campaign already exists');
      const campaign = { id: `cccc0000-0000-4000-8000-${String(campaigns.length + 3).padStart(12, '0')}`,
        name, description: (body.description as string | null) ?? null, status: 'active',
        default_ttl_days: (body.default_ttl_days as number | null) ?? null };
      campaigns.push(campaign);
      return ok(campaign);
    }
    const campaignId = path.match(/^\/api\/campaigns\/([^/]+)$/)?.[1];
    if (campaignId && method === 'PATCH') {
      if (!isAdmin) return error(403, 'Project management forbidden');
      const campaign = campaigns.find((item) => item.id === campaignId);
      if (!campaign) return error(404, 'Campaign not found');
      if (campaign.status !== 'active') return error(409, 'Completed or archived campaigns cannot be changed');
      if ('description' in body) campaign.description = body.description as string | null;
      if ('default_ttl_days' in body) campaign.default_ttl_days = body.default_ttl_days as number | null;
      if ('status' in body) campaign.status = String(body.status);
      return ok(campaign);
    }
    if (path === '/api/campaigns' && method === 'GET')
      return ok({
        items: campaigns
          .filter((c) => isAdmin || c.status === 'active' || Object.values(projects).some((p) => p.campaigns.includes(c.id) && myRole(p)))
          .map((c) => {
            const enrolled = Object.values(projects).filter((p) => p.campaigns.includes(c.id) && visible(p)).map((p) => p.name);
            return { ...c, projects: enrolled, my_projects: enrolled.filter((n) => myRole(projects[n])), enrollable: c.status === 'active' };
          }),
      });
    if (path === '/api/projects' && method === 'GET') {
      const items = Object.values(projects).filter(visible).map(row);
      return ok({ items, total: items.length, viewer, can_create: isAdmin, can_delete: false });
    }
    if (path === '/api/projects' && method === 'POST') {
      const name = String(body.name);
      projects[name] = {
        name, description: (body.description as string) ?? null, invite_only: Boolean(body.invite_only), created_by: viewer, memories: 0,
        members: { [viewer]: 'owner' }, memory_quota: null, memory_policy: {}, archived_at: null, archived_by: null, campaigns: [], teams: [], own_writes: 0, open_contradictions: 0,
      };
      return { status: 201, body: { name } };
    }
    let m = path.match(/^\/api\/projects\/([^/]+)(?:\/(.*))?$/);
    if (m) {
      const p = projects[decodeURIComponent(m[1])];
      const rest = m[2] ?? '';
      if (!p || !visible(p)) return error(404, 'Project not found');
      if (!rest && method === 'GET') return ok(detail(p));
      if (!rest && method === 'PATCH') {
        const fail = manageOrFail(p);
        if (fail) return fail;
        if (body.memory_quota !== undefined && body.memory_quota !== null && Number(body.memory_quota) < 1) return error(422, 'memory_quota must be a positive integer or null');
        for (const k of ['description', 'invite_only', 'memory_quota', 'memory_policy'] as const) if (k in body) (p as unknown as Record<string, unknown>)[k] = k === 'memory_policy' ? body[k] ?? {} : body[k];
        return ok(view(p));
      }
      if (rest === 'archive' || rest === 'unarchive') {
        const fail = manageOrFail(p, { archivedOk: true });
        if (fail) return fail;
        if ((rest === 'archive') === (p.archived_at !== null)) return error(409, `Project '${p.name}' is ${rest === 'archive' ? 'already' : 'not'} archived`);
        p.archived_at = rest === 'archive' ? now : null;
        p.archived_by = rest === 'archive' ? viewer : null;
        return ok(view(p));
      }
      if (rest === 'delete') {
        if (body.confirm !== p.name) return error(422, 'Confirmation does not match the project name');
        const fail = manageOrFail(p, { archivedOk: true });
        if (fail) return fail;
        if (count(p, 'owner') && !owns(p)) return error(403, 'Project management forbidden');
        if (!p.archived_at) return error(409, `Project '${p.name}' must be archived before it is deleted`);
        if (p.memories) return error(409, `Project '${p.name}' still holds memories`);
        delete projects[p.name];
        return { status: 204, body: null };
      }
      if (rest === 'join') {
        if (p.invite_only) return error(403, 'Project requires an invitation');
        if (p.archived_at) return error(409, `Project '${p.name}' is archived and read-only`);
        if (myRole(p)) return error(409, 'Already a project member');
        p.members[viewer] = 'member';
        return ok({ ok: true, role: 'member' });
      }
      if (rest === 'members' && method === 'POST') {
        const fail = manageOrFail(p);
        if (fail) return fail;
        const user = String(body.user_id);
        if (p.members[user]) return error(409, 'Project member already exists');
        p.members[user] = body.role as ProjectRole;
        return ok();
      }
      m = rest.match(/^members\/([^/]+)$/);
      if (m) {
        const user = decodeURIComponent(m[1]);
        const current = p.members[user];
        if (!current) return error(404, 'Project membership not found');
        if (method === 'DELETE') {
          const leaving = user === viewer;
          if (!leaving) {
            const fail = manageOrFail(p);
            if (fail) return fail;
            if (current === 'owner' && !owns(p)) return error(403, 'Project management forbidden');
          }
          if (current === 'owner' && count(p, 'owner') <= 1) return error(409, 'Cannot remove the last project owner');
          if (MANAGERS.includes(current) && managerCount(p) <= 1) return error(409, 'Cannot remove the last project admin');
          delete p.members[user];
          return { status: 204, body: null };
        }
        const next = body.role as ProjectRole;
        const fail = manageOrFail(p);
        if (fail) return fail;
        if ((current === 'owner' || next === 'owner') && !owns(p)) return error(403, 'Project management forbidden');
        if (current === 'owner' && next !== 'owner' && count(p, 'owner') <= 1) return error(409, 'Cannot remove the last project owner');
        if (MANAGERS.includes(current) && !MANAGERS.includes(next) && managerCount(p) <= 1) return error(409, 'Cannot remove the last project admin');
        p.members[user] = next;
        return ok({ user_id: user, role: next, role_label: LABEL[next], previous: current });
      }
      if (rest === 'campaigns' && method === 'POST') {
        const fail = manageOrFail(p);
        if (fail) return fail;
        const c = campaigns.find((x) => x.id === body.campaign_id);
        if (!c) return error(409, 'Campaign not found');
        if (c.status !== 'active') return error(409, `Campaign '${c.name}' is not active`);
        if (p.campaigns.includes(c.id)) return error(409, 'Project is already enrolled');
        p.campaigns.push(c.id);
        return ok();
      }
      m = rest.match(/^campaigns\/([^/]+)$/);
      if (m) {
        const fail = manageOrFail(p);
        if (fail) return fail;
        if (!p.campaigns.includes(m[1])) return error(409, 'Project is not enrolled in this campaign');
        p.campaigns = p.campaigns.filter((x) => x !== m![1]);
        return { status: 204, body: null };
      }
      if (rest === 'teams' && method === 'POST') {
        const fail = manageOrFail(p);
        if (fail) return fail;
        const id = String(body.team_id);
        if (!teams[id]) return error(404, 'Team not found');
        if (p.teams.includes(id)) return error(409, 'Team is already linked');
        p.teams.push(id);
        return ok();
      }
      m = rest.match(/^teams\/([^/]+)$/);
      if (m) {
        const fail = manageOrFail(p);
        if (fail) return fail;
        if (!p.teams.includes(m[1])) return error(404, 'Team not found');
        p.teams = p.teams.filter((x) => x !== m![1]);
        return { status: 204, body: null };
      }
      return undefined;
    }
    if (path === '/api/teams' && method === 'GET') {
      const items = Object.values(teams).filter(teamVisible).map(teamRow);
      return ok({ items, total: items.length, can_create: isAdmin });
    }
    if (path === '/api/teams' && method === 'POST') {
      if (!isAdmin) return error(403, 'Only administrators create teams');
      if (Object.values(teams).some((t) => t.name === body.name)) return error(409, 'Team already exists');
      const id = `aaaa0000-0000-4000-8000-${String(Object.keys(teams).length + 1).padStart(12, '0')}`;
      teams[id] = { id, name: String(body.name), description: (body.description as string) ?? null, invite_only: Boolean(body.invite_only), members: { [viewer]: 'lead' } };
      return { status: 201, body: { id, name: body.name } };
    }
    m = path.match(/^\/api\/teams\/([^/]+)(?:\/(.*))?$/);
    if (m) {
      const t = teams[m[1]];
      const rest = m[2] ?? '';
      if (!t || !teamVisible(t)) return error(404, 'Team not found');
      const lead = t.members[viewer] === 'lead';
      if (!rest && method === 'GET') return ok({ ...teamRow(t), members_list: Object.entries(t.members).map(([user_id, r]) => ({ user_id, role: r, joined_at: now })) });
      if (!rest && method === 'PATCH') {
        if (!lead) return error(403, 'Only a team lead can manage this team');
        Object.assign(t, body);
        return ok({ id: t.id, name: t.name, description: t.description, invite_only: t.invite_only });
      }
      if (rest === 'delete') {
        if (!lead) return error(403, 'Only a team lead can manage this team');
        if (body.confirm !== t.name) return error(422, 'Confirmation does not match the team name');
        delete teams[t.id];
        Object.values(projects).forEach((p) => (p.teams = p.teams.filter((x) => x !== t.id)));
        return { status: 204, body: null };
      }
      if (rest === 'join') {
        if (t.invite_only) return error(403, 'This team requires an invitation');
        if (t.members[viewer]) return error(409, 'Already a team member');
        t.members[viewer] = 'member';
        return ok();
      }
      if (rest === 'members' && method === 'POST') {
        if (!lead) return error(403, 'Only a team lead can manage this team');
        t.members[String(body.user_id)] = (body.role as 'lead' | 'member') ?? 'member';
        return ok();
      }
      m = rest.match(/^members\/([^/]+)$/);
      if (m) {
        const user = decodeURIComponent(m[1]);
        if (!t.members[user]) return error(404, 'Team not found');
        if (user !== viewer && !lead) return error(403, 'Only a team lead can manage this team');
        const leads = Object.values(t.members).filter((r) => r === 'lead').length;
        const next = method === 'DELETE' ? null : (body.role as 'lead' | 'member');
        if (t.members[user] === 'lead' && next !== 'lead' && leads <= 1) return error(403, 'A team keeps at least one lead');
        if (method === 'DELETE') delete t.members[user];
        else t.members[user] = next!;
        return method === 'DELETE' ? { status: 204, body: null } : ok({ user_id: user, role: next });
      }
    }
    return undefined;
  }

  return { handle };
}

/** Every Projects & teams route of the BFF, answered by one stateful mock per page. */
const ROUTES: [string, RegExp][] = [
  ['GET', /^\/api\/projects$/],
  ['POST', /^\/api\/projects$/],
  ['GET', /^\/api\/projects\/[^/]+$/],
  ['PATCH', /^\/api\/projects\/[^/]+$/],
  ['POST', /^\/api\/projects\/[^/]+\/(join|archive|unarchive|delete)$/],
  ['POST', /^\/api\/projects\/[^/]+\/members$/],
  ['PATCH', /^\/api\/projects\/[^/]+\/members\/[^/]+$/],
  ['DELETE', /^\/api\/projects\/[^/]+\/members\/[^/]+$/],
  ['POST', /^\/api\/projects\/[^/]+\/(campaigns|teams)$/],
  ['DELETE', /^\/api\/projects\/[^/]+\/(campaigns|teams)\/[^/]+$/],
  ['GET', /^\/api\/project-roles$/],
  ['GET', /^\/api\/campaigns$/],
  ['POST', /^\/api\/campaigns$/],
  ['PATCH', /^\/api\/campaigns\/[^/]+$/],
  ['GET', /^\/api\/teams$/],
  ['POST', /^\/api\/teams$/],
  ['GET', /^\/api\/teams\/[^/]+$/],
  ['PATCH', /^\/api\/teams\/[^/]+$/],
  ['POST', /^\/api\/teams\/[^/]+\/(join|delete|members)$/],
  ['PATCH', /^\/api\/teams\/[^/]+\/members\/[^/]+$/],
  ['DELETE', /^\/api\/teams\/[^/]+\/members\/[^/]+$/],
];

export default function projectsFixture(role: Role): BffFixture {
  const mock = createProjectsMock(role);
  return {
    routes: ROUTES,
    respond: (_role, method, path, _url, body) => {
      const answer = mock.handle(method, path, body);
      if (!answer) return undefined;
      return answer.status >= 400 ? reply(answer.status, answer.body) : answer.body;
    },
  };
}
