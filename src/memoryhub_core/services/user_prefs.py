"""Per-person preferences and tenant defaults: one source for the dashboard, MCP and Dreaming.

A person's effective preferences are the built-in defaults, overlaid by their
tenant's ``user_defaults``, overlaid by what the person saved. The dashboard
shows and edits them (``/api/me/prefs``); MCP ``write_memory`` applies the
default scope, weight and never-store choices to the person's agents; Dreaming
skips the conversations of a person who turned it off. All three read them
through :func:`prefs_for_identity` or :func:`load_prefs`.

The memory-behavior profile is versioned: each saved change bumps its
revision and keeps the previous few. Of the profile, the write path enforces
``personal_data`` (PII patterns) and the person's own never-store topics.
``credentials`` stays with the platform's secrets curation rule, which already
blocks every write that matches it, with its own message. The rest records
the person's intent for agent hosts (``PROFILE_ENFORCED``).

Changes are staged with their audit event in the caller's transaction, so an
audit failure rolls the change back. Callers commit.
"""

from __future__ import annotations

import copy
import re
import zoneinfo
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.agent_owner import AgentOwner
from memoryhub_core.models.user_prefs import TenantSettings, UserPreference
from memoryhub_core.services.audit import stage_event
from memoryhub_core.services.curation.scanner import scan_content

BEHAVIOR_SCHEMA = "memoryhub.memory-behavior/v1"
CATEGORIES = ("preferences", "project_decisions", "procedures", "facts")
EXCLUDES = ("credentials", "personal_data", "health", "customer_data")
CHOICES = {
    "confirmation": ("always", "sensitive", "never"),
    "cadence": ("every_turn", "session_end", "explicit"),
    "update": ("supersede", "branch", "ask"),
}
TEMPLATES: dict[str, dict[str, Any]] = {
    "balanced": {"include": list(CATEGORIES), "exclude": ["credentials"], "confirmation": "sensitive",
                 "cadence": "session_end", "update": "supersede"},
    "conservative": {"include": ["preferences", "project_decisions"], "exclude": list(EXCLUDES),
                     "confirmation": "always", "cadence": "explicit", "update": "ask"},
    "proactive": {"include": list(CATEGORIES), "exclude": ["credentials"], "confirmation": "never",
                  "cadence": "every_turn", "update": "supersede"},
}
# What the MCP write path applies from the profile; the rest is recorded intent.
PROFILE_ENFORCED = ("personal_data", "custom_exclude")
_SCANS = {"personal_data": "pii"}

WRITE_SCOPES = ("user", "project", "campaign", "role")
MAX_TOPICS = 20
MAX_TOPIC_LENGTH = 200
HISTORY = 5
BEHAVIOR_KEYS = ("template", "include", "exclude", "custom_exclude", "confirmation", "cadence", "update")

BUILTIN_USER_DEFAULTS = {
    "write": {"default_scope": "user", "default_weight": 0.7},
    "behavior_template": "balanced",
    "dreaming_enabled": True,
}
DEFAULT_FADE_AFTER_DAYS = 30
BUILTIN_TENANT = {
    "organization": {"name": "", "contact_email": None, "time_zone": "UTC"},
    "user_defaults": BUILTIN_USER_DEFAULTS,
    "governance": {"notify_review_reads": True},
}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class PreferenceError(ValueError):
    """A preferences or tenant settings document that does not validate."""


class SettingsForbiddenError(PermissionError):
    """The viewer may not read or change these settings."""


@dataclass
class PrefsView:
    user_id: str
    prefs: dict
    behavior: dict
    behavior_history: list[dict]
    notifications_seen_at: datetime | None
    saved: bool


# ---------------------------------------------------------------- validation


def _merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _check_keys(doc: Any, shape: dict, where: str) -> None:
    """Reject keys the shape does not name, so a typo never saves silently."""
    if not isinstance(doc, dict):
        raise PreferenceError(f"{where or 'The document'} must be an object")
    for key, value in doc.items():
        if key not in shape:
            raise PreferenceError(f"Unknown setting: {where + '.' if where else ''}{key}")
        if isinstance(shape[key], dict):
            _check_keys(value, shape[key], f"{where + '.' if where else ''}{key}")


def _choice(value: Any, allowed: tuple, name: str) -> str:
    if value not in allowed:
        raise PreferenceError(f"{name} must be one of: {', '.join(allowed)}")
    return value


def _weight(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
        raise PreferenceError(f"{name} must be a number from 0 to 1")
    return round(float(value), 2)


def _flag(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise PreferenceError(f"{name} must be true or false")
    return value


def _subset(value: Any, allowed: tuple, name: str) -> list[str]:
    if not isinstance(value, list) or any(v not in allowed for v in value):
        raise PreferenceError(f"{name} may contain only: {', '.join(allowed)}")
    return [v for v in allowed if v in value]


def _topics(value: Any) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_TOPICS:
        raise PreferenceError(f"Never-store topics must be a list of at most {MAX_TOPICS}")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip() or len(item.strip()) > MAX_TOPIC_LENGTH:
            raise PreferenceError(f"Each never-store topic must be 1 to {MAX_TOPIC_LENGTH} characters")
        topic = " ".join(item.split())
        if topic.casefold() not in {t.casefold() for t in out}:
            out.append(topic)
    return out


def template_behavior(name: str) -> dict:
    return {"template": name, **copy.deepcopy(TEMPLATES[name]), "custom_exclude": []}


_USER_SHAPE = {
    "write": {"default_scope": None, "default_weight": None},
    "dreaming": {"enabled": None, "fade_after_days": None},
    "onboarding": {"dismissed": None},
    "behavior": {key: None for key in BEHAVIOR_KEYS},
}


def validate_prefs(doc: dict) -> dict:
    """The full preferences document, normalized; raises PreferenceError."""
    _check_keys(doc, _USER_SHAPE, "")
    w, b = doc["write"], doc["behavior"]
    behavior = {
        "template": _choice(b["template"], (*TEMPLATES, "custom"), "behavior.template"),
        "include": _subset(b["include"], CATEGORIES, "behavior.include"),
        "exclude": _subset(b["exclude"], EXCLUDES, "behavior.exclude"),
        "custom_exclude": _topics(b["custom_exclude"]),
        **{k: _choice(b[k], allowed, f"behavior.{k}") for k, allowed in CHOICES.items()},
    }
    # A named template that no longer matches its settings is custom.
    template = TEMPLATES.get(behavior["template"])
    if template and any(behavior[k] != template[k] for k in template):
        behavior["template"] = "custom"
    fade_days = doc["dreaming"]["fade_after_days"]
    if type(fade_days) is not int or not 14 <= fade_days <= 365:
        raise PreferenceError("dreaming.fade_after_days must be an integer from 14 to 365")
    return {
        "write": {"default_scope": _choice(w["default_scope"], WRITE_SCOPES, "write.default_scope"),
                  "default_weight": _weight(w["default_weight"], "write.default_weight")},
        "dreaming": {"enabled": _flag(doc["dreaming"]["enabled"], "dreaming.enabled"),
                     "fade_after_days": fade_days},
        "onboarding": {"dismissed": _flag(doc["onboarding"]["dismissed"], "onboarding.dismissed")},
        "behavior": behavior,
    }


_TENANT_SHAPE = {
    "organization": {"name": None, "contact_email": None, "time_zone": None},
    "user_defaults": {"write": {"default_scope": None, "default_weight": None}, "behavior_template": None,
                      "dreaming_enabled": None},
    "governance": {"notify_review_reads": None},
}


def validate_tenant(doc: dict) -> dict:
    _check_keys(doc, _TENANT_SHAPE, "")
    org, d = doc["organization"], doc["user_defaults"]
    name = org["name"]
    if not isinstance(name, str) or len(name.strip()) > 200:
        raise PreferenceError("organization.name must be text of at most 200 characters")
    email = org["contact_email"]
    if email in ("", None):
        email = None
    elif not isinstance(email, str) or len(email) > 254 or not _EMAIL.match(email):
        raise PreferenceError("organization.contact_email must be an email address")
    zone = org["time_zone"]
    if not isinstance(zone, str) or zone not in zoneinfo.available_timezones() and zone != "UTC":
        raise PreferenceError("organization.time_zone must be an IANA time zone")
    return {
        "organization": {"name": name.strip(), "contact_email": email, "time_zone": zone},
        "user_defaults": {
            "write": {"default_scope": _choice(d["write"]["default_scope"], WRITE_SCOPES,
                                               "user_defaults.write.default_scope"),
                      "default_weight": _weight(d["write"]["default_weight"], "user_defaults.write.default_weight")},
            "behavior_template": _choice(d["behavior_template"], tuple(TEMPLATES), "user_defaults.behavior_template"),
            "dreaming_enabled": _flag(d["dreaming_enabled"], "user_defaults.dreaming_enabled"),
        },
        "governance": {"notify_review_reads": _flag(doc["governance"]["notify_review_reads"],
                                                    "governance.notify_review_reads")},
    }


def defaults_for(tenant_values: dict) -> dict:
    """What a person who saved nothing gets in this tenant."""
    d = tenant_values["user_defaults"]
    return {
        "write": dict(d["write"]),
        "dreaming": {"enabled": d["dreaming_enabled"], "fade_after_days": DEFAULT_FADE_AFTER_DAYS},
        "onboarding": {"dismissed": False},
        "behavior": template_behavior(d["behavior_template"]),
    }


def _changed(before: dict, after: dict, prefix: str = "") -> list[str]:
    paths = []
    for key in after:
        a, b = before.get(key), after[key]
        path = f"{prefix}{key}"
        if isinstance(a, dict) and isinstance(b, dict) and key != "behavior":
            paths += _changed(a, b, path + ".")
        elif a != b:
            paths.append(path)
    return paths


def _at_path(values: dict, path: str) -> Any:
    current = values
    for key in path.split("."):
        current = current[key]
    return current


# ------------------------------------------------------------------- tenant


async def tenant_values(db: AsyncSession, tenant_id: str) -> tuple[dict, TenantSettings | None]:
    row = await db.get(TenantSettings, tenant_id)
    return _merge(BUILTIN_TENANT, row.values if row else {}), row


def _require_admin(access: Access) -> None:
    if access.principal.role != "admin":
        raise SettingsForbiddenError("Only platform admins manage tenant settings")


async def get_tenant_settings(db: AsyncSession, access: Access) -> tuple[dict, TenantSettings | None]:
    _require_admin(access)
    return await tenant_values(db, access.principal.tenant_id)


async def update_tenant_settings(db: AsyncSession, access: Access, patch: dict) -> tuple[dict, TenantSettings]:
    """Apply a partial change; the change and its audit event commit together."""
    _require_admin(access)
    tenant = access.principal.tenant_id
    _check_keys(patch, _TENANT_SHAPE, "")
    await db.execute(insert(TenantSettings).values(tenant_id=tenant, values={})
                     .on_conflict_do_nothing(index_elements=["tenant_id"]))
    row = (await db.execute(select(TenantSettings).where(TenantSettings.tenant_id == tenant)
                            .with_for_update().execution_options(populate_existing=True))).scalar_one()
    before = _merge(BUILTIN_TENANT, row.values or {})
    after = validate_tenant(_merge(before, patch))
    changed = _changed(before, after)
    if changed:
        row.values = after
        row.updated_by = access.principal.username
        row.updated_at = datetime.now(UTC)
        stage_event(db, actor_id=access.principal.username, tenant_id=tenant,
                    event_type="settings.tenant_changed", scope="tenant", owner_id=access.principal.username,
                    metadata={"changed": changed,
                              "before": {path: _at_path(before, path) for path in changed},
                              "after": {path: _at_path(after, path) for path in changed}})
        await db.flush()
    return after, row


# --------------------------------------------------------------------- person


def _behavior_view(behavior: dict, revision: int, updated_at: datetime | None) -> dict:
    return {"schema": BEHAVIOR_SCHEMA, "revision": revision,
            "updated_at": updated_at.isoformat() if updated_at else None, **behavior}


async def load_prefs(db: AsyncSession, tenant_id: str, user_id: str) -> PrefsView:
    """The person's effective preferences in their tenant."""
    values, _ = await tenant_values(db, tenant_id)
    row = await db.get(UserPreference, (tenant_id, user_id))
    defaults = defaults_for(values)
    saved = row is not None and row.prefs is not None
    prefs = validate_prefs(_merge(defaults, row.prefs)) if saved else defaults
    return PrefsView(
        user_id=user_id,
        prefs=prefs,
        behavior=_behavior_view(prefs["behavior"], row.behavior_revision if row else 0,
                                row.behavior_updated_at if row else None),
        behavior_history=list(row.behavior_history) if row else [],
        notifications_seen_at=row.notifications_seen_at if row else None,
        saved=saved,
    )


def _require_person(access: Access) -> None:
    if access.principal.role != "user":
        raise SettingsForbiddenError("Preferences belong to people who use agents; platform admins have none")


async def get_my_prefs(db: AsyncSession, access: Access) -> PrefsView:
    _require_person(access)
    return await load_prefs(db, access.principal.tenant_id, access.principal.username)


async def _locked_row(db: AsyncSession, tenant_id: str, user_id: str) -> UserPreference:
    await db.execute(insert(UserPreference).values(tenant_id=tenant_id, user_id=user_id)
                     .on_conflict_do_nothing(index_elements=["tenant_id", "user_id"]))
    return (await db.execute(
        select(UserPreference)
        .where(UserPreference.tenant_id == tenant_id, UserPreference.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one()


async def update_my_prefs(db: AsyncSession, access: Access, patch: dict) -> PrefsView:
    """Apply a partial change to the viewer's preferences with its audit event.

    The row is locked, so two saves never lose each other's change or reuse
    a profile revision. A save that changes nothing writes nothing.
    """
    _require_person(access)
    tenant, user = access.principal.tenant_id, access.principal.username
    _check_keys(patch, _USER_SHAPE, "")
    values, _ = await tenant_values(db, tenant)
    row = await _locked_row(db, tenant, user)
    before = validate_prefs(_merge(defaults_for(values), row.prefs or {}))
    after = validate_prefs(_merge(before, patch))
    changed = _changed(before, after)
    if not changed and row.prefs is not None:
        return await load_prefs(db, tenant, user)
    now = datetime.now(UTC)
    # The first save records the profile the person now has, even an unchanged default.
    if "behavior" in changed or row.prefs is None:
        if row.prefs is not None:
            previous = _behavior_view(before["behavior"], row.behavior_revision, row.behavior_updated_at)
            row.behavior_history = [previous, *(row.behavior_history or [])][:HISTORY]
        row.behavior_revision = (row.behavior_revision or 0) + 1
        row.behavior_updated_at = now
    row.prefs = after
    row.updated_at = now
    stage_event(db, actor_id=user, tenant_id=tenant, event_type="settings.preferences_changed", scope="user",
                owner_id=user, metadata={"changed": changed or ["saved_defaults"],
                                         "behavior_revision": row.behavior_revision})
    await db.flush()
    return PrefsView(user_id=user, prefs=after,
                     behavior=_behavior_view(after["behavior"], row.behavior_revision, row.behavior_updated_at),
                     behavior_history=list(row.behavior_history), notifications_seen_at=row.notifications_seen_at,
                     saved=True)


async def mark_notifications_seen(db: AsyncSession, access: Access, until: datetime | None = None) -> datetime:
    """Mark the feed read up to ``until`` (now by default); the mark never moves back."""
    tenant, user = access.principal.tenant_id, access.principal.username
    now = datetime.now(UTC)
    until = min(until or now, now)
    row = await _locked_row(db, tenant, user)
    if row.notifications_seen_at is None or row.notifications_seen_at < until:
        row.notifications_seen_at = until
    await db.flush()
    return row.notifications_seen_at


# ----------------------------------------------------------- agents and MCP


async def person_for_identity(db: AsyncSession, tenant_id: str, identity: str) -> str:
    """The person an agent acts for (the dashboard owner binding), else the identity itself."""
    owner = (await db.execute(
        select(AgentOwner.owner).where(AgentOwner.tenant_id == tenant_id, AgentOwner.client_id == identity)
    )).scalar_one_or_none()
    return owner or identity


async def prefs_for_identity(db: AsyncSession, tenant_id: str, identity: str) -> tuple[str, dict]:
    """``(person, effective preferences)`` for an agent or a person, within one tenant."""
    person = await person_for_identity(db, tenant_id, identity)
    return person, (await load_prefs(db, tenant_id, person)).prefs


def never_store_hit(content: str, prefs: dict) -> str | None:
    """Why the person's preferences forbid storing ``content``, or None.

    Applies the enforced part of the profile: PII patterns for
    ``personal_data`` and the person's own topics as whole words,
    case-insensitively. Secrets are the curation pipeline's to block.
    """
    behavior = prefs["behavior"]
    for category, pattern_set in _SCANS.items():
        if category in behavior["exclude"] and scan_content(content, pattern_set):
            return category.replace("_", " ")
    for topic in behavior["custom_exclude"]:
        if re.search(rf"(?<!\w){re.escape(topic)}(?!\w)", content, re.IGNORECASE):
            return topic
    return None
