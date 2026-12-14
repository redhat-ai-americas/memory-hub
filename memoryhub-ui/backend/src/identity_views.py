"""How a client or identity looks to a viewer: owner, last use, status.

Shared by the client routes (``routes.py``) and the identity routes
(``identities_adapter.py``). Who may see an identity's activity is decided
by ``Access.can_see_identity_activity`` in Core.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.authorization import Access
from src.config import Settings

STALE_AFTER = timedelta(days=30)


def people(settings: Settings) -> set[str]:
    """Person names this deployment knows (its user and admin lists; RoleBindings with #744)."""
    return {name.strip() for names in (settings.ui_allowed_users, settings.ui_admin_users)
            for name in names.split(",") if name.strip()}


def _parse(value) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _status(active: bool, created_at, last_used_at, visible: bool) -> str | None:
    if not visible:
        return None
    if not active:
        return "revoked"
    now = datetime.now(UTC)
    last, created = _parse(last_used_at), _parse(created_at)
    if last is None:
        return "new" if created is not None and now - created < STALE_AFTER else "stale"
    return "stale" if now - last >= STALE_AFTER else "active"


def identity_view(access: Access, client: dict) -> dict:
    """A client as this viewer may see it.

    The owner's name stays in the auth service (#738): the view says only
    whether the client is bound to a person (``bound``) and whether that
    person is the viewer (``owned``). Last use and status appear where the
    viewer may see the identity's activity.
    """
    visible = access.can_see_identity_activity(client["client_id"], client.get("identity_type"))
    return {
        "client_id": client["client_id"], "name": client.get("client_name"),
        "identity_type": client.get("identity_type"), "scopes": client.get("default_scopes", []),
        "active": client.get("active", False) if visible else None,
        "created_at": client.get("created_at"),
        "bound": client.get("owner") is not None, "owned": client["client_id"] in access.agents,
        "last_used_at": client.get("last_used_at") if visible else None,
        "status": _status(client.get("active", False), client.get("created_at"), client.get("last_used_at"),
                          visible),
    }


def admin_directory_view(client: dict) -> dict:
    """The deliberately small metadata projection used by the admin table.

    Admins may see an identity's status, last call and the person or tenant
    it acts for in this directory. Identity detail returns the same projection;
    no activity counts, credential details, memory, or other fields are added.
    """
    identity_type = client.get("identity_type")
    owner = client.get("owner")
    return {
        "client_id": client["client_id"],
        "name": client.get("client_name"),
        "identity_type": identity_type,
        "acts_for": owner or ("tenant" if identity_type == "service" else None),
        "last_call": client.get("last_used_at"),
        "status": _status(
            client.get("active", False),
            client.get("created_at"),
            client.get("last_used_at"),
            visible=True,
        ),
    }
