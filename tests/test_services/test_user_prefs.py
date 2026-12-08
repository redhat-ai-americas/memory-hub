"""Preferences documents and the never-store check, without a database.

Storage, locking, tenant isolation and the HTTP routes are covered against
PostgreSQL in memoryhub-ui/backend/tests/test_preferences_pg.py.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from memoryhub_core.services import user_prefs
from memoryhub_core.services.user_prefs import BUILTIN_TENANT, PreferenceError, defaults_for, validate_prefs


def _prefs(**behavior):
    prefs = defaults_for(BUILTIN_TENANT)
    prefs["behavior"].update(behavior)
    return prefs


def test_defaults_follow_the_tenant_template():
    tenant = user_prefs._merge(BUILTIN_TENANT, {"user_defaults": {"behavior_template": "conservative",
                                                                  "write": {"default_weight": 0.3}}})
    prefs = defaults_for(user_prefs.validate_tenant(tenant))
    assert prefs["behavior"]["template"] == "conservative" and prefs["write"]["default_weight"] == 0.3
    assert validate_prefs(prefs) == prefs
    assert prefs["dreaming"]["fade_after_days"] == 30


def test_personal_fade_period_is_normalized_and_validated():
    prefs = defaults_for(BUILTIN_TENANT)
    prefs["dreaming"]["fade_after_days"] = 45
    assert validate_prefs(prefs)["dreaming"]["fade_after_days"] == 45


def test_a_template_that_no_longer_matches_becomes_custom_and_topics_do_not_count():
    assert validate_prefs(_prefs(custom_exclude=["salary"]))["behavior"]["template"] == "balanced"
    assert validate_prefs(_prefs(cadence="every_turn"))["behavior"]["template"] == "custom"


def test_lists_are_normalized():
    behavior = validate_prefs(_prefs(include=["facts", "preferences"], custom_exclude=["  my  salary ", "MY SALARY"]))
    assert behavior["behavior"]["include"] == ["preferences", "facts"]
    assert behavior["behavior"]["custom_exclude"] == ["my salary"]


def test_tenant_policy_contains_the_shared_capability_defaults():
    policy = user_prefs.validate_tenant(user_prefs._merge({}, user_prefs.BUILTIN_TENANT))
    assert policy["retrieval"] == {
        "max_results": 10,
        "max_response_tokens": 4000,
        "session_focus_weight": 0.4,
        "full_content_threshold": 0.8,
        "rerank": True,
        "cache_optimized_ordering": True,
        "realtime_push": True,
    }
    assert policy["quotas"]["connection_methods"] == "oauth_keys"
    assert policy["audit"]["retention"]["conversation_days"] == 90


@pytest.mark.parametrize("patch", [
    {"retrieval": {"max_results": 0}},
    {"retrieval": {"max_response_tokens": 99}},
    {"curation": {"compaction": "always"}},
    {"quotas": {"key_lifetime_days": 400}},
    {"audit": {"retention": {"purge_schedule": "hourly"}}},
])
def test_tenant_capability_settings_are_validated(patch):
    with pytest.raises(PreferenceError):
        user_prefs.validate_tenant(user_prefs._merge(user_prefs.BUILTIN_TENANT, patch))


@pytest.mark.asyncio
async def test_memory_quota_is_checked_in_core():
    db = AsyncMock()
    db.get.return_value = SimpleNamespace(values={"quotas": {"tenant_memory_quota": 3}})
    result = MagicMock()
    result.scalar_one.return_value = 3
    db.execute.return_value = result

    with pytest.raises(user_prefs.TenantQuotaExceededError, match="tenant memory quota"):
        await user_prefs.enforce_memory_quota(
            db, tenant_id="tenant-a", scope="user", scope_id=None,
        )


@pytest.mark.parametrize("change", [
    {"write": {"default_weight": True}},
    {"write": {"default_weight": -0.1}},
    {"dreaming": {"enabled": "no"}},
    {"dreaming": {"fade_after_days": 13}},
    {"dreaming": {"fade_after_days": 366}},
    {"dreaming": {"fade_after_days": True}},
    {"behavior": {"confirmation": "sometimes"}},
    {"behavior": {"exclude": ["credentials", "passwords"]}},
    {"behavior": {"custom_exclude": [""]}},
    {"extra": {}},
])
def test_invalid_documents_are_refused(change):
    with pytest.raises(PreferenceError):
        validate_prefs(user_prefs._merge(defaults_for(BUILTIN_TENANT), change))


@pytest.mark.parametrize("content, behavior, hit", [
    ("Her salary review is in March", {"custom_exclude": ["salary"]}, "salary"),
    ("SALARY bands", {"custom_exclude": ["salary"]}, "salary"),
    ("The salaryman novel", {"custom_exclude": ["salary"]}, None),
    ("Uses C++ daily", {"custom_exclude": ["c++"]}, "c++"),
    ("Reach me at alice@example.com", {"exclude": ["personal_data"]}, "personal data"),
    ("Reach me at alice@example.com", {"exclude": ["credentials"]}, None),
    # Secrets are the curation pipeline's to block, with its own message.
    ("token = 'abcdefgh12345678'", {"exclude": ["credentials"]}, None),
])
def test_never_store_applies_the_enforced_part_of_the_profile(content, behavior, hit):
    assert user_prefs.never_store_hit(content, _prefs(**behavior)) == hit
