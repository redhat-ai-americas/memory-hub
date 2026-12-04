# Tenant client policy and trusted issuers

The tenant settings capability owns `memoryhub_tenant_settings`. The auth
service reads its `quotas` document for credential decisions; it does not
write a second policy record. The dashboard exposes the effective policy at
`GET /api/clients/policy` and derives scope choices from the verified viewer.

`connection_methods` controls token grants and API-key validation. New API
keys expire after `key_lifetime_days`, unless another permitted lifetime is
requested. `key_lifetime_max_days` is enforced by auth. Existing keys without
an expiry receive a 90-day transition period in auth migration 008. Changing
the tenant setting applies to future issuance and validation; it does not
extend keys already issued. Clients are restricted to the assignable scopes
for their identity type, and service clients cannot acquire personal or
unscoped read access through the auth admin API.

Trusted issuers are scoped to one tenant. An admin registers an HTTPS issuer,
an audience and pinned public RS256 JWKs. The registration is inactive until
the admin presents a signed proof token with that issuer, audience and a
service-account subject. The auth service does not fetch arbitrary JWKS URLs.
Token exchange accepts a verified issuer's JWT only for a client in that
tenant. Kubernetes TokenReview remains the fallback for cluster tokens.
Issuer changes and their audit events commit in the same auth transaction.

The auth migration follows its own revision chain (`007_api_key_expiry` → `008_trusted_issuers`); the tenant
settings table and audit log come from the Core migrations. Deploy Core
tenant settings before enabling auth policy enforcement.
