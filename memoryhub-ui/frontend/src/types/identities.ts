/** GET /api/users: OAuth clients merged with memory owners. */
export interface UserRow {
  name: string;
  owner_id: string;
  identity_type: 'user' | 'service' | 'unknown' | string;
  memory_count: number | null;
  last_active: string | null;
}

export interface IdentityRow {
  id: string;
  name: string;
  type: 'user' | 'user agent' | 'service';
  scopes: string[];
  client: boolean;
  active: boolean;
  public: boolean;
  created_at: string | null;
  bound_to: string | null;
  /** The person this agent belongs to (explicit owner or driver binding). */
  owner?: string | null;
  roles: string[];
  memory_count: number;
  last_active: string | null;
  active_now: boolean;
  /** Optional, newer servers. */
  client_id?: string | null;
  suspended_incident?: string | null;
}

export interface IdentitiesResponse {
  items: IdentityRow[];
  auth_available: boolean;
  /** memories / agents: optional, newer servers. */
  roles: { name: string; members: number; memories?: number; agents?: number }[];
  counts: { all: number; users: number; user_agents: number; service_agents: number; roles: number };
}

export interface IdentityDetail extends IdentityRow {
  grant: string | null;
  scope_matrix: { tier: string; read: boolean; write: string }[] | null;
  activity_24h: { searches: number; writes: number; denied: number; total: number };
  hourly: { hour: string; count: number }[];
  agents: { id: string; name: string }[];
}

export interface ClientResponse {
  client_id: string;
  client_name: string;
  identity_type: 'user' | 'service';
  tenant_id: string;
  default_scopes: string[];
  active: boolean;
  public?: boolean;
  created_at: string;
  updated_at: string;
  /** This person owns the client (bound owner); only owners rotate credentials. */
  owned?: boolean;
}

export interface CredentialRow extends ClientResponse {
  grant: string;
  last_used: string | null;
  status: 'new' | 'active' | 'stale' | 'revoked';
  /** Optional, newer servers: the person a user agent belongs to, and an incident suspension. */
  owner?: string | null;
  suspended_incident?: string | null;
}

export interface CredentialsResponse {
  auth_available: boolean;
  issuer: string | null;
  clients: CredentialRow[];
  api_keys: CredentialRow[];
  issuers: { name: string; kind?: string; description?: string; status?: string }[];
}

export interface ClientCreatedResponse extends ClientResponse {
  client_secret: string;
  api_key: string | null;
}

export interface SecretRotatedResponse {
  client_id: string;
  client_secret: string;
  api_key: string | null;
}

export interface ApiKeyRotatedResponse {
  client_id: string;
  api_key: string;
}

export interface CreateClientPayload {
  client_id: string;
  client_name: string;
  identity_type: 'user' | 'service';
  tenant_id: string;
  default_scopes: string[];
}

export interface UpdateClientPayload {
  client_name?: string;
  active?: boolean;
  default_scopes?: string[];
}

export type VerifyStatus = 'pass' | 'warn' | 'fail' | 'not_run';

export interface VerifyCheck {
  id: string;
  title: string;
  status: VerifyStatus;
  category: string | null;
  category_label: string | null;
  code: string | null;
  explanation: string;
  next_action: string | null;
  source: 'dashboard' | 'host';
  duration_ms: number | null;
}

export interface VerifyResult {
  id: string;
  created_at: string;
  schema: string;
  source: 'dashboard' | 'host';
  produced_by: Record<string, string | null>;
  started_at: string | null;
  finished_at: string | null;
  context: Record<string, unknown>;
  checks: VerifyCheck[];
  summary: { pass: number; warn: number; fail: number; not_run: number; state: 'pass' | 'warn' | 'fail' | 'partial' };
}

export interface VerifyList {
  schema: string;
  checks: { id: string; title: string }[];
  categories: { id: string; label: string }[];
  host_command: string | null;
  results: VerifyResult[];
}
