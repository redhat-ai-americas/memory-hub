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
  my_role: 'admin' | 'member' | null;
  /** The project's creator. */
  owner: string;
}

/** GET /api/projects/{name}. */
export interface ProjectDetail extends ProjectRow {
  /** Platform admin who is a project admin: may add and remove members. */
  can_manage: boolean;
  can_delete: boolean;
  members_list: { user_id: string; role: 'admin' | 'member' | string; joined_at: string | null }[];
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

export type ProjectRole = 'owner' | 'manager' | 'contributor' | 'viewer';

export interface TeamRow {
  id: string;
  name: string;
  description: string | null;
  created_by: string;
  created_at: string;
  members: { user_id: string; role: 'lead' | 'member'; added_at: string }[];
  projects: string[];
}

export interface TeamsResponse {
  items: TeamRow[];
  counts: { teams: number; people: number };
}

export interface CampaignRow {
  id: string;
  name: string;
  description: string | null;
  status: string;
  default_ttl_days: number | null;
  projects: string[];
  memories: number;
  created_at: string;
  updated_at: string;
}
