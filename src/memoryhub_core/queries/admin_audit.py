"""Audit & forensics for platform admins: the tenant's audit log without people.

An Admin sees what agents and services did to shared data, never what a
person did (#667). Every rule below is part of the SQL ``WHERE`` clause, so
rows that would reveal a person never leave the database: they are not
counted, paged, sorted or aggregated. Only ``owner_id`` and ``metadata`` are
also redacted in the select list.

A row is visible to an Admin when either

- its scope is one the Admin moderates (``Access.moderation_scopes``, never
  ``user``), and both its actor and its driver are *service identities*:
  ``oauth_clients`` rows of the tenant with ``identity_type = 'service'``
  that no person owns (no dashboard owner binding); or
- the Admin did it themselves, in any scope but ``user``.

So personal memories, people's own actions, and the actions of a person's
own agents (``identity_type = 'user'`` or an owner binding) are never shown,
nor counted. An owner that is not a service identity or the Admin is
returned as ``None``; metadata keeps only keys from ``SAFE_METADATA``
(search text and free-text reasons are dropped).

Forensics ("what did this agent know?") lists, for one visible service
identity and a time window, its sessions, the memories search served it (by
call), its reads and its other events, with the same visibility rule.

The window is capped by the tenant's audit retention
(``audit.retention.summary_days``) and paging is by keyset, so deep pages
cost the same as the first one on a large log.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, case, column, exists, func, literal, or_, select, table, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.agent_owner import AgentOwner
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.audit_events import READ_EVENT, SERVED_EVENT
from memoryhub_core.models.memory import MemoryNode

MAX_PAGE = 200
TOTAL_CAP = 10_000
MAX_FORENSIC_WINDOW = timedelta(days=7)
MAX_FORENSIC_EVENTS = 2_000
SESSION_LOOKBACK = timedelta(hours=24)
SESSION_EVENT = "session.registered"

# Metadata an Admin may see: identifiers, outcomes and classifications, never free text.
SAFE_METADATA = frozenset({
    "auth_method", "blocked_by", "changed", "delivery", "incident_reference", "kind", "origin", "outcome",
    "query_id", "rank", "request_id", "rule", "session_id", "target_scope",
})

# The auth service's table, shared in the same database (alembic: external table).
_clients = table("oauth_clients", column("client_id"), column("identity_type"), column("tenant_id"))


class ForensicsNotFoundError(LookupError):
    """The identity is not a service identity this Admin may investigate."""


class AdminAuditForbiddenError(PermissionError):
    """Only platform admins read the tenant audit log."""


def _require_admin(access: Access) -> None:
    if access.principal.role != "admin":
        raise AdminAuditForbiddenError("Audit & forensics is for platform admins")


def service_identity(identity, tenant: str):
    """SQL: ``identity`` is a service identity of the tenant that no person owns."""
    return and_(
        exists(select(literal(1)).select_from(_clients).where(
            _clients.c.client_id == identity, _clients.c.tenant_id == tenant, _clients.c.identity_type == "service")),
        ~exists(select(literal(1)).where(AgentOwner.tenant_id == tenant, AgentOwner.client_id == identity)),
    )


def visible(access: Access):
    """SQL predicate for audit rows an Admin may see; applied before counting or paging."""
    tenant = access.principal.tenant_id
    me = access.principal.username
    shared = and_(
        AuditLog.scope.in_(sorted(access.moderation_scopes)),
        or_(AuditLog.actor_id == me, service_identity(AuditLog.actor_id, tenant)),
        or_(AuditLog.driver_id == AuditLog.actor_id, AuditLog.driver_id == me,
            service_identity(AuditLog.driver_id, tenant)),
    )
    own = and_(AuditLog.actor_id == me, AuditLog.driver_id == me)
    return and_(AuditLog.tenant_id == tenant, AuditLog.scope != "user", or_(shared, own))


def _owner(access: Access):
    tenant = access.principal.tenant_id
    shown = or_(AuditLog.owner_id == access.principal.username, service_identity(AuditLog.owner_id, tenant))
    return case((shown, AuditLog.owner_id), else_=None).label("owner_id")


def _columns(access: Access):
    return (AuditLog.id, AuditLog.timestamp, AuditLog.event_type, AuditLog.actor_id, AuditLog.driver_id,
            AuditLog.scope, _owner(access), AuditLog.memory_id, AuditLog.decision, AuditLog.event_metadata)


def redact(metadata: dict | None) -> dict:
    return {k: v for k, v in (metadata or {}).items() if k in SAFE_METADATA}


@dataclass(frozen=True)
class Event:
    id: int
    timestamp: datetime
    event_type: str
    actor_id: str
    driver_id: str
    scope: str
    owner_id: str | None
    memory_id: object
    decision: str
    metadata: dict


def _event(row) -> Event:
    return Event(row.id, row.timestamp, row.event_type, row.actor_id, row.driver_id, row.scope, row.owner_id,
                 row.memory_id, row.decision, redact(row.event_metadata))


def encode_cursor(event: Event) -> str:
    return base64.urlsafe_b64encode(f"{event.timestamp.isoformat()}|{event.id}".encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    try:
        at, ident = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        return datetime.fromisoformat(at), int(ident)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("Invalid cursor") from exc


async def events(db: AsyncSession, access: Access, *, days: int, retention_days: int,
                 event_types: list[str] | None = None, decision: str | None = None, actor: str | None = None,
                 scope: str | None = None, memory_id=None, sort: str = "newest", cursor: str | None = None,
                 per_page: int = 50) -> dict:
    """One page of the tenant log as an Admin may see it, newest (or oldest) first."""
    _require_admin(access)
    days = max(1, min(days, retention_days))
    per_page = max(1, min(per_page, MAX_PAGE))
    where = [visible(access), AuditLog.timestamp >= datetime.now(UTC) - timedelta(days=days)]
    if event_types:
        where.append(AuditLog.event_type.in_(event_types))
    if decision:
        where.append(AuditLog.decision == decision)
    if actor:
        where.append(AuditLog.actor_id == actor)
    if scope:
        where.append(AuditLog.scope == scope)
    if memory_id is not None:
        where.append(AuditLog.memory_id == memory_id)
    key = tuple_(AuditLog.timestamp, AuditLog.id)
    page_where = list(where)
    if cursor:
        at, ident = decode_cursor(cursor)
        page_where.append(key < tuple_(at, ident) if sort == "newest" else key > tuple_(at, ident))
    order = ((AuditLog.timestamp.desc(), AuditLog.id.desc()) if sort == "newest"
             else (AuditLog.timestamp.asc(), AuditLog.id.asc()))
    rows = (await db.execute(select(*_columns(access)).where(*page_where).order_by(*order)
                             .limit(per_page + 1))).all()
    items = [_event(r) for r in rows[:per_page]]
    capped = (await db.execute(select(func.count()).select_from(
        select(AuditLog.id).where(*where).limit(TOTAL_CAP + 1).subquery()))).scalar_one()
    return {
        "items": items,
        "next_cursor": encode_cursor(items[-1]) if len(rows) > per_page else None,
        "total": min(capped, TOTAL_CAP),
        "total_capped": capped > TOTAL_CAP,
        "days": days,
    }


async def actors(db: AsyncSession, access: Access) -> list[dict]:
    """The service identities an Admin may filter by or investigate."""
    _require_admin(access)
    tenant = access.principal.tenant_id
    rows = (await db.execute(
        select(_clients.c.client_id).where(_clients.c.tenant_id == tenant, _clients.c.identity_type == "service",
                                           service_identity(_clients.c.client_id, tenant))
        .order_by(_clients.c.client_id)
    )).scalars().all()
    return [{"id": r} for r in rows]


async def forensics(db: AsyncSession, access: Access, *, actor: str, start: datetime, end: datetime) -> dict:
    """What one service identity was given and did between ``start`` and ``end``."""
    _require_admin(access)
    tenant = access.principal.tenant_id
    if end <= start or end - start > MAX_FORENSIC_WINDOW:
        raise ValueError(f"The window must be positive and at most {MAX_FORENSIC_WINDOW.days} days")
    allowed = (await db.execute(select(service_identity(literal(actor), tenant)))).scalar_one()
    if not allowed:
        raise ForensicsNotFoundError(actor)

    sessions = (await db.execute(
        select(AuditLog.timestamp, AuditLog.event_metadata)
        .where(AuditLog.tenant_id == tenant, AuditLog.actor_id == actor, AuditLog.event_type == SESSION_EVENT,
               AuditLog.decision == "allowed", AuditLog.timestamp >= start - SESSION_LOOKBACK,
               AuditLog.timestamp <= end)
        .order_by(AuditLog.timestamp)
    )).all()
    rows = (await db.execute(
        select(*_columns(access))
        .where(visible(access), AuditLog.actor_id == actor, AuditLog.timestamp >= start, AuditLog.timestamp <= end)
        .order_by(AuditLog.timestamp, AuditLog.id).limit(MAX_FORENSIC_EVENTS + 1)
    )).all()
    found = [_event(r) for r in rows[:MAX_FORENSIC_EVENTS]]

    def session_at(at: datetime) -> str | None:
        current = None
        for s_at, meta in sessions:
            if s_at <= at:
                current = (meta or {}).get("session_id")
        return current

    calls: dict[str, dict] = {}
    reads, others = [], []
    for e in found:
        if e.event_type == SERVED_EVENT:
            qid = str(e.metadata.get("query_id") or f"event-{e.id}")
            call = calls.setdefault(qid, {"query_id": qid, "at": e.timestamp, "session_id": session_at(e.timestamp),
                                          "served": []})
            call["served"].append(e)
        elif e.event_type == READ_EVENT:
            reads.append(e)
        else:
            others.append(e)
    ids = {e.memory_id for e in found if e.memory_id is not None}
    nodes = {}
    if ids:
        nodes = {n.id: n for n in (await db.execute(
            select(MemoryNode).where(MemoryNode.id.in_(ids), access.clause())
        )).scalars()}
    return {
        "actor": actor,
        "start": start,
        "end": end,
        "sessions": [{"session_id": (m or {}).get("session_id"), "at": at} for at, m in sessions],
        "calls": sorted(calls.values(), key=lambda c: c["at"]),
        "reads": reads,
        "events": others,
        "nodes": nodes,
        "truncated": len(rows) > MAX_FORENSIC_EVENTS,
    }
