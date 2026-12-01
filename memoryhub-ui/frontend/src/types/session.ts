export type Scope = 'user' | 'project' | 'campaign' | 'role' | 'organizational' | 'enterprise' | string;

/** BFF roles (backend-admin-user-roles): admin moderates granted shared scopes
 *  and cannot see personal memories; user owns memories and
 *  reads what RBAC allows. operator: the moment before /api/me answers. */
export type Role = 'admin' | 'user' | 'operator';

/** GET /api/me (MeResponse). */
export interface Me {
  username: string;
  name: string;
  email: string | null;
  initials: string;
  source: string;
  role: 'admin' | 'user';
  tenant_id: string;
  capabilities: {
    individual_activity: boolean;
    clients: {
      can_create: boolean;
      identity_types: ('user' | 'service')[];
      scopes: string[];
      default_scopes: string[];
    };
  };
  /** Admins: the scopes whose content stays hidden from them. */
  access?: { hidden_scopes: string[]; break_glass: null } | null;
  /** Where this person may write from the dashboard. */
  write?: { scopes: string[]; project_ids: string[] | null; campaign_ids: string[] | null; owner_id: string } | null;
  /** MemoryHub Labs is on in this deployment (MEMORYHUB_UI_LABS): Labs screens may show. */
  labs?: boolean;
}

export type SignupMode = 'open' | 'domain' | 'invite' | 'closed';

export interface AuthStatus {
  mode: 'oauth-proxy' | 'api-key' | 'accounts' | 'open';
  authenticated: boolean;
  api_key_login: boolean;
  local_accounts: boolean;
  user: string | null;
  role: Role;
  cluster_domain: string | null;
  setup_required: boolean;
  setup_token_required?: boolean;
  accounts_available?: boolean;
  organization?: string | null;
  signup?: { mode: SignupMode; require_approval: boolean; allowed_domains: string[] };
  password_min_length?: number;
}

export interface SetupPayload {
  setup_token?: string;
  organization: { name: string; contact_email: string };
  admin: { username: string; email: string; display_name: string; password: string };
  signup: { mode: SignupMode; allowed_domains: string[]; require_approval: boolean };
  privacy: {
    admin_readable_scopes: string[];
    break_glass: boolean;
    break_glass_hours: number;
    break_glass_approvers: number;
    notify_owner: boolean;
  };
  security: { session_hours: number; password_min_length: number };
}

export interface RegisterPayload {
  username: string;
  email: string;
  display_name: string;
  password: string;
  job_title?: string;
  requested_projects: string[];
  invite_code?: string;
  accept_privacy: boolean;
}

export interface NavCounts {
  review_queue: number;
  memories: number;
}

export interface PublicConfig {
  mcp_url: string;
  auth_url: string;
}

export interface NavFeatures {
  knowledge?: number;
  documents?: number;
  packs?: number;
  checks?: number;
  check_runs?: number;
  search_runs?: number;
  jobs?: number;
}

export interface DirectoryEntry {
  id: string;
  name: string;
  kind: 'person' | 'agent' | 'service';
  /** For agents: the person they belong to. */
  owner: string | null;
}
