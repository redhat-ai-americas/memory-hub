import { del, enc, get, patch, post } from './http';
import type {
  CampaignRow,
  MemoryPolicy,
  ProjectDetail,
  ProjectRole,
  ProjectRoleOption,
  ProjectsResponse,
  TeamDetail,
  TeamRole,
  TeamsResponse,
} from '@/types/projects';

type Ok = { ok: boolean };

export interface ProjectSettings {
  description?: string | null;
  invite_only?: boolean;
  memory_quota?: number | null;
  memory_policy?: MemoryPolicy | null;
}

export interface ProjectView {
  name: string;
  description: string | null;
  invite_only: boolean;
  memory_quota: number | null;
  memory_policy: MemoryPolicy;
  archived: boolean;
  archived_at: string | null;
  archived_by: string | null;
}

/** Projects, members and roles, archive state, campaigns and team links (#720, #728). */
export const projectsApi = {
  list: (mine = false) => get<ProjectsResponse>(`/projects${mine ? '?mine=true' : ''}`),
  get: (name: string) => get<ProjectDetail>(`/projects/${enc(name)}`),
  roles: () => get<{ items: ProjectRoleOption[] }>('/project-roles'),
  create: (body: { name: string; description?: string; invite_only: boolean; members?: { user_id: string; role: 'member' | 'admin' | 'viewer' }[] }) =>
    post<{ name: string }>('/projects', body),
  /** Only the fields present change; null clears description, quota or policy. */
  update: (name: string, body: ProjectSettings) => patch<ProjectView>(`/projects/${enc(name)}`, body),
  archive: (name: string) => post<ProjectView>(`/projects/${enc(name)}/archive`),
  unarchive: (name: string) => post<ProjectView>(`/projects/${enc(name)}/unarchive`),
  /** The project must be archived and hold no memories; confirm repeats its name. */
  remove: (name: string, confirm: string) => post<void>(`/projects/${enc(name)}/delete`, { confirm }),
  join: (name: string) => post<Ok & { role: ProjectRole }>(`/projects/${enc(name)}/join`),
  addMember: (name: string, user_id: string, role: 'member' | 'admin' | 'viewer') =>
    post<Ok>(`/projects/${enc(name)}/members`, { user_id, role }),
  setRole: (name: string, userId: string, role: ProjectRole) =>
    patch<{ user_id: string; role: ProjectRole; role_label: string; previous: ProjectRole }>(`/projects/${enc(name)}/members/${enc(userId)}`, { role }),
  removeMember: (name: string, userId: string) => del<void>(`/projects/${enc(name)}/members/${enc(userId)}`),
  enroll: (name: string, campaignId: string) => post<Ok>(`/projects/${enc(name)}/campaigns`, { campaign_id: campaignId }),
  leaveCampaign: (name: string, campaignId: string) => del<void>(`/projects/${enc(name)}/campaigns/${enc(campaignId)}`),
  /** Records that a team works on the project; grants no access. */
  linkTeam: (name: string, teamId: string) => post<Ok>(`/projects/${enc(name)}/teams`, { team_id: teamId }),
  unlinkTeam: (name: string, teamId: string) => del<void>(`/projects/${enc(name)}/teams/${enc(teamId)}`),
  campaigns: () => get<{ items: CampaignRow[] }>('/campaigns'),
  createCampaign: (body: { name: string; description?: string | null; default_ttl_days?: number | null }) =>
    post<CampaignRow>('/campaigns', body),
  updateCampaign: (id: string, body: { description?: string | null; default_ttl_days?: number | null; status?: 'active' | 'completed' | 'archived' }) =>
    patch<CampaignRow>(`/campaigns/${enc(id)}`, body),
};

export const teamsApi = {
  list: (mine = false) => get<TeamsResponse>(`/teams${mine ? '?mine=true' : ''}`),
  get: (id: string) => get<TeamDetail>(`/teams/${enc(id)}`),
  create: (body: { name: string; description?: string; invite_only: boolean }) => post<{ id: string; name: string }>('/teams', body),
  update: (id: string, body: { name?: string; description?: string | null; invite_only?: boolean }) =>
    patch<{ id: string; name: string; description: string | null; invite_only: boolean }>(`/teams/${enc(id)}`, body),
  remove: (id: string, confirm: string) => post<void>(`/teams/${enc(id)}/delete`, { confirm }),
  join: (id: string) => post<Ok>(`/teams/${enc(id)}/join`),
  addMember: (id: string, user_id: string, role: TeamRole = 'member') => post<Ok>(`/teams/${enc(id)}/members`, { user_id, role }),
  setRole: (id: string, userId: string, role: TeamRole) => patch<{ user_id: string; role: TeamRole }>(`/teams/${enc(id)}/members/${enc(userId)}`, { role }),
  removeMember: (id: string, userId: string) => del<void>(`/teams/${enc(id)}/members/${enc(userId)}`),
};
