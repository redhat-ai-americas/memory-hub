"""Small, dependency-free policy contract shared by Core and Auth."""

CLIENT_POLICY_DEFAULTS = {
    "connection_methods": "oauth_keys",
    "key_lifetime_days": 90,
    "key_lifetime_max_days": 365,
}


def client_policy_values(document: dict | None) -> dict:
    """Return the effective client settings from a stored tenant document."""
    quotas = (document or {}).get("quotas") or {}
    return {key: quotas.get(key, default) for key, default in CLIENT_POLICY_DEFAULTS.items()}
