export interface ClientPolicy {
  connection_methods: 'oauth' | 'oauth_keys';
  key_lifetime_days: number;
  key_lifetime_max_days: number;
  can_create: boolean;
  identity_types: string[];
  scopes: string[];
  default_scopes: string[];
}

export interface TrustedIssuer {
  id: string;
  issuer: string;
  audience: string;
  key_ids: string[];
  active: boolean;
  verified_at: string | null;
}
