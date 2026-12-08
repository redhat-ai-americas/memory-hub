"""Audit & forensics (#732) over HTTP, for platform admins.

Thin routes over ``memoryhub_core.queries.admin_audit``, which decides in SQL
what an Admin may see: shared scopes they moderate, and only what service
identities (or the Admin) did. People, their personal memories and their own
agents never appear, not even as counts (#667). Nothing here builds SQL.

- ``GET /api/admin/audit``: the tenant log, filtered, sorted and paged by
  cursor; the window is capped by the tenant's audit retention.
- ``GET /api/admin/audit/actors``: service identities to filter by.
- ``GET /api/admin/audit/forensics``: what one service identity was served,
  read and did in a time window, grouped by search call and session.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from memoryhub_core.models.audit_events import EVENT_TYPES
from memoryhub_core.queries import admin_audit
from memoryhub_core.services import user_prefs
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import Access, AccessDep
from src.database import get_db

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]


def _require_admin(access: Access) -> None:
    if access.principal.role != "admin":
        raise HTTPException(status_code=403, detail="Audit & forensics is for platform admins")


def _label(event_type: str) -> str:
    known = EVENT_TYPES.get(event_type)
    return known.label if known else event_type


def _event(e: admin_audit.Event) -> dict:
    return {
        "id": e.id, "timestamp": e.timestamp, "event_type": e.event_type, "operation": _label(e.event_type),
        "actor_id": e.actor_id, "driver_id": e.driver_id, "scope": e.scope, "owner_id": e.owner_id,
        "memory_id": str(e.memory_id) if e.memory_id else None, "decision": e.decision, "metadata": e.metadata,
    }


async def _retention(db: AsyncSession, access: Access) -> int:
    policy = await user_prefs.tenant_policy(db, access.principal.tenant_id)
    return policy["audit"]["retention"]["summary_days"]


@router.get("/api/admin/audit")
async def admin_audit_log(
    db: DbDep, access: AccessDep,
    days: Annotated[int, Query(ge=1, le=3650)] = 7,
    event_type: Annotated[list[str] | None, Query()] = None,
    decision: Literal["allowed", "denied"] | None = None,
    actor: Annotated[str | None, Query(max_length=255)] = None,
    scope: Literal["project", "campaign", "role", "organizational", "enterprise", "session", "tenant"] | None = None,
    memory_id: uuid.UUID | None = None,
    sort: Literal["newest", "oldest"] = "newest",
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    per_page: Annotated[int, Query(ge=1, le=admin_audit.MAX_PAGE)] = 50,
):
    _require_admin(access)
    retention = await _retention(db, access)
    try:
        page = await admin_audit.events(db, access, days=days, retention_days=retention, event_types=event_type,
                                        decision=decision, actor=actor, scope=scope, memory_id=memory_id,
                                        sort=sort, cursor=cursor, per_page=per_page)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "items": [_event(e) for e in page["items"]], "next_cursor": page["next_cursor"],
        "total": page["total"], "total_capped": page["total_capped"], "days": page["days"],
        "retention_days": retention, "sort": sort, "per_page": per_page,
        "scopes": sorted(access.moderation_scopes),
    }


@router.get("/api/admin/audit/actors")
async def admin_audit_actors(db: DbDep, access: AccessDep):
    _require_admin(access)
    return {"items": await admin_audit.actors(db, access)}


@router.get("/api/admin/audit/forensics")
async def admin_audit_forensics(
    db: DbDep, access: AccessDep,
    actor: Annotated[str, Query(min_length=1, max_length=255)],
    start: datetime | None = Query(default=None, alias="from"),
    end: datetime | None = Query(default=None, alias="to"),
):
    _require_admin(access)
    end = end or datetime.now(UTC)
    start = start or end - timedelta(hours=1)
    if start.tzinfo is None or end.tzinfo is None:
        raise HTTPException(status_code=422, detail="from and to must include a time zone")
    try:
        found = await admin_audit.forensics(db, access, actor=actor, start=start, end=end)
    except admin_audit.ForensicsNotFoundError as exc:
        raise HTTPException(status_code=404, detail="No service identity with that name") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    nodes = found["nodes"]

    def memory(memory_id) -> dict | None:
        node = nodes.get(memory_id)
        if node is None:
            return None
        return {"id": str(node.id), "scope": node.scope, "version": node.version,
                "stub": node.stub if access.can_see_content(node) else None,
                "deleted": node.deleted_at is not None}

    return {
        "actor": found["actor"], "from": found["start"], "to": found["end"], "truncated": found["truncated"],
        "sessions": found["sessions"],
        "calls": [{
            "query_id": c["query_id"], "at": c["at"], "session_id": c["session_id"],
            "served": [{**_event(e), "memory": memory(e.memory_id)} for e in c["served"]],
        } for c in found["calls"]],
        "reads": [{**_event(e), "memory": memory(e.memory_id)} for e in found["reads"]],
        "events": [{**_event(e), "memory": memory(e.memory_id) if e.memory_id else None} for e in found["events"]],
    }
