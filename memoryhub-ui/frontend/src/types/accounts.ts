export interface AccountRow {
  id: string;
  username: string;
  email: string;
  display_name: string;
  role: 'admin' | 'user';
  status: 'active' | 'pending' | 'disabled';
  job_title: string | null;
  requested_projects: string[];
  created_at: string;
  last_login_at: string | null;
  approved_by: string | null;
  invited_by: string | null;
  /** Optional, newer servers: counts and live state for the people table. */
  projects?: number;
  agents?: number;
  last_active_at?: string | null;
  incident_ref?: string | null;
  superuser?: boolean;
}

export interface InviteRow {
  id: string;
  code: string;
  role: 'admin' | 'user';
  email: string | null;
  note: string | null;
  created_by: string;
  created_at: string;
  expires_at: string;
  used_by: string | null;
  state: 'open' | 'used' | 'expired' | 'revoked';
  revoked_by?: string | null;
  revoke_reason?: string | null;
}

export interface AccountsResponse {
  items: AccountRow[];
  counts: { all: number; pending: number; admins: number; disabled: number };
  invites: InviteRow[];
}

export interface InviteCreated {
  code: string;
  role: 'admin' | 'user';
  email: string | null;
  expires_at: string;
  link: string;
}
