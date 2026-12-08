// Projects & teams (#720, #728): responses of the project, team and campaign
// routes, mirroring memoryhub-ui/backend/src/human_adapters.py and
// projects_teams_adapter.py (PR #752).

/** Stored project roles. "admin" is shown as Project manager, "member" as Contributor. */
export type ProjectRole = 'owner' | 'admin' | 'member' | 'viewer';
export type TeamRole = 'lead' | 'member';
export type AgentLoading = 'eager' | 'on_demand' | 'off';

export interface MemoryPolicy {
  agent_loading?: AgentLoading;
  default_ttl_days?: number;
}

/** Counted for the caller only: never another person's activity. */
export interface ProjectStats {
  own_writes: number;
  quota_used: number | null;
  open_contradictions: number;
  agent_loading: AgentLoading | null;
}

/** One row of GET /api/projects. */
export interface ProjectRow {
  name: string;
  description: string | null;
  invite_only: boolean;
  created_at: string;
  created_by: string;
  memories: number;
  last_write: string | null;
  members: number;
  campaigns: { id: string; name: string; status: string }[];
  /** The viewer's own role in the project, if they are a member. */
  my_role: ProjectRole | null;
  my_role_label: string | null;
  /** Current owners have the owner role; the creator may no longer own the project. */
  owner: string | null;
  owners?: string[];
  archived: boolean;
  archived_at: string | null;
  archived_by: string | null;
  memory_quota: number | null;
  memory_policy: MemoryPolicy;
  teams: { id: string; name: string }[];
  can_write: boolean;
  can_join: boolean;
  stats: ProjectStats;
}

export interface ProjectMember {
  user_id: string;
  role: ProjectRole | string;
  joined_at: string | null;
}

/** GET /api/projects/{name}. */
export interface ProjectDetail extends ProjectRow {
  /** Settings, roster and links: a dashboard admin with a managing role on an active project. */
  can_manage: boolean;
  /** Archive and unarchive: a managing role, archived or not. */
  can_archive: boolean;
  /** Grant or revoke ownership: an owner. */
  can_grant_owner: boolean;
  /** Archived, and the caller is an owner (or a manager when the project has no owner). */
  can_delete: boolean;
  members_list: ProjectMember[];
  focus_history: { focus: string; count: number }[] | null;
  focus_available: boolean;
}

export interface ProjectsResponse {
  items: ProjectRow[];
  total: number;
  viewer: string;
  can_create: boolean;
  can_delete: boolean;
}

export interface ProjectRoleOption {
  role: ProjectRole;
  label: string;
}

/** GET /api/teams row. */
export interface TeamRow {
  id: string;
  name: string;
  description: string | null;
  invite_only: boolean;
  created_at: string;
  members: number;
  my_role: TeamRole | null;
  /** Linked projects the viewer may see; a link grants no project access. */
  projects: string[];
  can_join: boolean;
  can_manage: boolean;
}

export interface TeamDetail extends TeamRow {
  members_list: { user_id: string; role: TeamRole; joined_at: string }[];
}

export interface TeamsResponse {
  items: TeamRow[];
  total: number;
  can_create: boolean;
}

/** GET /api/campaigns row. */
export interface CampaignRow {
  id: string;
  name: string;
  description: string | null;
  status: string;
  default_ttl_days: number | null;
  projects: string[];
  my_projects: string[];
  enrollable: boolean;
}
