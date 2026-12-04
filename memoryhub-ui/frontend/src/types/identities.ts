/** GET /api/users: OAuth clients merged with memory owners. */
export interface UserRow {
  name: string;
  owner_id: string;
  identity_type: 'user' | 'service' | 'unknown' | string;
  memory_count: number | null;
  last_active: string | null;
}

export interface ClientResponse {
  client_id: string;
  client_name: string;
  identity_type: 'user' | 'service';
  tenant_id: string;
  default_scopes: string[];
  active: boolean | null;
  public?: boolean;
  created_at: string;
  updated_at: string;
  /** This person owns the client (bound owner); only owners rotate credentials. */
  owned?: boolean;
  /** The owner's name is never included; Admins may only know whether an agent is bound. */
  bound?: boolean | null;
  /** Hidden by the BFF for user agents when the viewer is an administrator. */
  last_used_at?: string | null;
  status?: 'new' | 'active' | 'stale' | 'revoked' | null;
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

export interface ApiKey {
  id: string;
  client_id: string;
  prefix: string;
  label: string;
  created_by: string | null;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  revoked_by: string | null;
}

export interface ApiKeyCreated extends ApiKey {
  api_key: string;
}

export interface ApiKeysResponse {
  items: ApiKey[];
}

export interface ServiceKey extends ApiKey {
  client_name: string;
  client_active: boolean;
}

export interface ServiceKeysPage {
  items: ServiceKey[];
  total: number;
  limit: number;
  offset: number;
}

export interface NewApiKey {
  label: string;
  expires_in_days?: number;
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

/**
 * Agents, identities and API keys (memoryhub-ui/backend identities_adapter.py).
 *
 * The owner's name stays in the auth service: a view says only whether the
 * identity is bound to a person and whether that person is the viewer. Last
 * use, status and activity of a user agent are its owner's activity, so an
 * Admin gets them as null; a revoked identity is always "revoked".
 */

export type IdentityStatus = 'new' | 'active' | 'stale' | 'revoked';
export type IdentityType = 'user' | 'service';

export interface IdentityView {
  client_id: string;
  name: string | null;
  identity_type: IdentityType;
  scopes: string[];
  active: boolean | null;
  created_at: string | null;
  /** Bound to a person (an owner binding exists). */
  bound: boolean;
  /** The viewer is that person. */
  owned: boolean;
  /** Null when never used or not visible to this viewer. */
  last_used_at: string | null;
  /** Null when not visible to this viewer (never null for a revoked identity). */
  status: IdentityStatus | null;
  /** Tenant-scoped role grants, projected only for platform admins. */
  roles?: string[];
  /** Admin directory-only projection. Never present on identity detail responses. */
  acts_for?: string | null;
  /** Admin directory-only timestamp; does not include event details or counts. */
  last_call?: string | null;
}

/** Admin table contract. Personal identity detail and credential fields are absent by design. */
export interface AdminIdentityDirectoryRow {
  client_id: string;
  name: string | null;
  identity_type: IdentityType;
  acts_for: string | null;
  last_call: string | null;
  status: IdentityStatus;
  roles: string[];
}

export interface IdentityDirectoryPerson {
  username: string;
  display_name: string | null;
  status: 'active' | 'disabled' | 'not_signed_in';
  last_call: string | null;
}

export interface IdentitiesResponse<TIdentity = IdentityView> {
  items: TIdentity[];
  stale_after_days: number;
  /** Auth-owned count of service identity keys; null for a person. */
  service_api_keys?: number | null;
}

export interface IdentityActivity {
  hours: number;
  searches: number;
  writes: number;
  denied: number;
  total: number;
  hourly: { hour: string; count: number }[];
}

export interface IdentityDetail extends IdentityView {
  /** Null when the viewer may not see this identity's activity. */
  activity_24h: IdentityActivity | null;
}

export interface ApiKey {
  id: string;
  client_id: string;
  prefix: string;
  label: string;
  created_by: string | null;
  created_at: string;
  expires_at: string | null;
  /** Null when never used or not visible to this viewer. */
  last_used_at: string | null;
  revoked_at: string | null;
  revoked_by: string | null;
}

export interface ApiKeyCreated extends ApiKey {
  /** Plaintext, returned once. */
  api_key: string;
}

export interface ApiKeysResponse {
  items: ApiKey[];
}

export interface NewApiKey {
  label: string;
  expires_in_days?: number;
}
