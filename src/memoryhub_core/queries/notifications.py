"""The notification feed, read from ``audit_log``.

A notification is an audit event someone else caused that concerns the
person: a decision or (by tenant policy) a reviewer's read on their request,
a contradiction reported on a memory they or their agents own, an incident
action by a platform service on such a memory, and a change an Admin made to
one of their agents. Nothing is written when these happen besides the audit
event itself, so a decision commits without any notification storage.

"Read" is a per-person mark (``UserPreference.notifications_seen_at``):
everything up to it is read. Items carry no memory content and do not name
who reported a contradiction; the screens they link to apply their own rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.audit import AuditLog

WINDOW_DAYS = 90
MAX_ITEMS = 50

REQUEST_KIND = {
    "promotion": "promotion",
    "shared_knowledge": "shared-knowledge",
    "project_access": "project access",
    "restore": "restore",
    "hard_delete": "hard delete",
}


@dataclass(frozen=True)
class Kind:
    kind: str
    severity: str
    person: bool  # owner_id is the person (True) or one of the person's identities (False)


# event type -> what the bell calls it; owner_id meaning follows the audit catalogue.
EVENTS: dict[str, Kind] = {
    "request.decided": Kind("review", "info", True),
    "request.read": Kind("reads", "info", True),
    "memory.contradiction_reported": Kind("contradiction", "warning", False),
    "admin.quarantine": Kind("break_glass", "danger", False),
    "admin.restore": Kind("break_glass", "danger", False),
    "admin.hard_delete": Kind("break_glass", "danger", False),
    "identity.owner_changed": Kind("identity", "warning", True),
    "identity.suspended": Kind("identity", "warning", True),
    "identity.resumed": Kind("identity", "info", True),
    "identity.key_revoked": Kind("identity", "warning", True),
}


def _types(notify_review_reads: bool) -> list[str]:
    return [t for t in EVENTS if notify_review_reads or t != "request.read"]


def _concerns(access: Access, types: list[str]):
    person = [t for t in types if EVENTS[t].person]
    identity = [t for t in types if not EVENTS[t].person]
    mine = access.identities
    return and_(
        AuditLog.tenant_id == access.principal.tenant_id,
        AuditLog.decision == "allowed",
        AuditLog.timestamp >= datetime.now(UTC) - timedelta(days=WINDOW_DAYS),
        or_(and_(AuditLog.event_type.in_(person), AuditLog.owner_id == access.principal.username),
            and_(AuditLog.event_type.in_(identity), AuditLog.owner_id.in_(mine))),
        # What the person or their agents did themselves is not news to them.
        AuditLog.actor_id.not_in(mine),
        or_(AuditLog.driver_id.is_(None), AuditLog.driver_id.not_in(mine)),
    )


def _request(meta: dict) -> str:
    kind = REQUEST_KIND.get(meta.get("kind"))
    return f"Your {kind} request" if kind else "Your request"


def _text(event: AuditLog) -> tuple[str, str, str]:
    """Title, body and dashboard link; no memory content and no reporter names."""
    meta = event.event_metadata or {}
    request_id = meta.get("request_id")
    memory_href = f"/memory/{event.memory_id}" if event.memory_id else "/memories"
    match event.event_type:
        case "request.decided":
            outcome = meta.get("outcome") if meta.get("outcome") in ("approved", "rejected") else "decided"
            return (f"{_request(meta)} was {outcome}", "Open it to see the reviewer's reason.",
                    f"/review?tab=decided&id={request_id}" if request_id else "/review?tab=decided")
        case "request.read":
            return ("A reviewer opened your request", f"{_request(meta)} is being reviewed.",
                    f"/review?id={request_id}" if request_id else "/review")
        case "memory.contradiction_reported":
            return ("A contradiction was reported on your memory",
                    "An observation disagrees with it. Review the report or revise the memory.", memory_href)
        case "admin.quarantine" | "admin.restore" | "admin.hard_delete":
            action = {"admin.quarantine": "quarantined", "admin.restore": "restored from quarantine",
                      "admin.hard_delete": "removed permanently"}[event.event_type]
            ref = meta.get("incident_reference")
            return (f"A memory of yours was {action} for an incident",
                    f"Incident reference: {ref}." if ref else "The reason is recorded in the audit log.",
                    "/memories" if event.event_type == "admin.hard_delete" else memory_href)
        case _:
            action = {"identity.owner_changed": "changed the owner of", "identity.suspended": "suspended",
                      "identity.resumed": "resumed", "identity.key_revoked": "revoked a key of"}[event.event_type]
            return (f"An Admin {action} one of your agents", "See your agents and API keys.", "/identities")


async def feed(db: AsyncSession, access: Access, *, seen_at: datetime | None, notify_review_reads: bool,
               limit: int = MAX_ITEMS) -> dict:
    """The person's newest notifications and how many are unread."""
    where = _concerns(access, _types(notify_review_reads))
    rows = (await db.execute(
        select(AuditLog).where(where).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc())
        .limit(min(limit, MAX_ITEMS))
    )).scalars().all()
    unread_where = [where] if seen_at is None else [where, AuditLog.timestamp > seen_at]
    unread = (await db.execute(select(func.count()).select_from(AuditLog).where(*unread_where))).scalar_one()
    items = []
    for event in rows:
        spec = EVENTS[event.event_type]
        title, body, href = _text(event)
        items.append({
            "id": str(event.id), "kind": spec.kind, "severity": spec.severity, "event_type": event.event_type,
            "title": title, "body": body, "href": href, "at": event.timestamp.isoformat(),
            "unread": seen_at is None or event.timestamp > seen_at,
        })
    return {"items": items, "unread": unread, "seen_at": seen_at.isoformat() if seen_at else None}
