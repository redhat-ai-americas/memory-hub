"""Audit read models over HTTP: access log, usage, reads of my memories, my activity.

Thin routes over ``memoryhub_core.queries.audit`` (queries and the definition
of agent usage) and ``Access`` (who may see what). Nothing here builds SQL.

- ``GET /api/memory/{id}/access-log``: events on a memory and its versions,
  for its author and, for a project memory, the project's admins.
- ``GET /api/memory/{id}/usage``: served, used and skipped counts for any
  reader of the memory. Counts only, no names.
- ``GET /api/usage/summary``: the same counts across the viewer's memories
  (user) or the tenant's shared memories (admin).
- ``GET /api/me/reads``: who read the viewer's memories (users only).
- ``GET /api/audit/event-types``: the audit event catalogue (names, labels,
  domains), for filters on My activity and Audit & forensics.
- ``GET /api/audit``: the viewer's own activity (users only). The tenant-wide
  audit for admins belongs to Audit & forensics (#732) and shows no
  individual activity (#667).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.audit_events import EVENT_TYPES, catalogue
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.queries import audit as audit_queries
from memoryhub_core.queries import memories as memory_queries
from memoryhub_core.services import user_prefs
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import Access, AccessDep
from src.database import get_db
from src.human_adapters import _human_can_see_content

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]
Days = Annotated[int, Query(ge=1, le=365)]
Page = Annotated[int, Query(ge=1)]
PerPage = Annotated[int, Query(ge=1, le=audit_queries.MAX_PAGE)]


def _label(event_type: str) -> str:
    """Plain-language name of an event type, from the Core catalogue."""
    known = EVENT_TYPES.get(event_type)
    return known.label if known else event_type


async def _readable_memory(db: AsyncSession, access: Access, memory_id: uuid.UUID) -> MemoryNode:
    node = await memory_queries.get_memory_row(db, memory_id, access.principal.tenant_id, live=True)
    if node is None or node.deleted_at is not None or not access.can_read(node):
        raise HTTPException(status_code=404, detail="Memory not found")
    return node


def _people_only(access: Access) -> None:
    if not access.sees_individual_activity:
        raise HTTPException(status_code=403, detail="Per-person activity is not shown to admins")


def _event(access: Access, event: AuditLog, node: MemoryNode | None = None) -> dict:
    metadata = dict(event.event_metadata or {})
    return {
        "id": event.id, "timestamp": event.timestamp, "event_type": event.event_type,
        "operation": _label(event.event_type),
        "actor_id": event.actor_id, "driver_id": event.driver_id,
        "actor_type": "dashboard" if metadata.get("origin") == "dashboard" else None,
        "scope": event.scope, "owner_id": event.owner_id,
        "memory_id": str(event.memory_id) if event.memory_id else None,
        "memory_stub": node.stub if node is not None and _human_can_see_content(access, node) else None,
        "memory_version": node.version if node is not None else None,
        "decision": event.decision, "metadata": metadata,
    }


@router.get("/api/memory/{memory_id}/access-log")
async def memory_access_log(memory_id: uuid.UUID, db: DbDep, access: AccessDep, page: Page = 1,
                            per_page: PerPage = 50, days: Days = 30):
    node = await _readable_memory(db, access, memory_id)
    if not access.can_view_access_log(node):
        raise HTTPException(status_code=403, detail="Only the author and project admins see who read this memory")
    tenant = access.principal.tenant_id
    ids = await audit_queries.version_ids(db, node.id, tenant)
    total, events = await audit_queries.access_log(db, ids, tenant, page=page, per_page=per_page, days=days)
    return {"total": total, "page": page, "per_page": per_page, "days": days,
            "items": [_event(access, e, node) for e in events]}


@router.get("/api/memory/{memory_id}/usage")
async def memory_usage(memory_id: uuid.UUID, db: DbDep, access: AccessDep, days: Days = 30):
    node = await _readable_memory(db, access, memory_id)
    if not access.sees_individual_activity:
        raise HTTPException(status_code=403, detail="Individual memory usage is not shown to administrators")
    tenant = access.principal.tenant_id
    ids = await audit_queries.version_ids(db, node.id, tenant)
    usage = await audit_queries.memory_usage(db, ids, tenant, days)
    return {**usage, "full_text": node.weight >= 0.8}


@router.get("/api/usage/summary")
async def usage_summary(db: DbDep, access: AccessDep, days: Days = 30):
    summary = await audit_queries.usage_summary(db, access, days)
    for item in summary["skipped_most"]:
        item["id"] = str(item["id"])
    return {**summary, "by_kind": None}


@router.get("/api/me/reads")
async def my_reads(db: DbDep, access: AccessDep, days: Days = 30, who: Literal["others", "all"] = "others"):
    _people_only(access)
    data = await audit_queries.reads_of_mine(db, access, days=days, others_only=who == "others")
    identities = access.identities

    def stub(node: MemoryNode | None) -> str:
        return node.stub if node is not None and _human_can_see_content(access, node) else "Memory not available"

    readers = [{
        "actor_id": r.actor_id, "driver_id": r.driver_id, "count": r.count, "denied": r.denied, "last": r.last,
        "kinds": ["read"], "memories": r.memories, "yours": r.actor_id in identities,
        "via_dashboard": bool(r.via_dashboard), "reason": None,
        "reason_kind": "own" if r.actor_id in identities else None,
    } for r in data["readers"]]
    return {
        "summary": {"reads_by_others": data["reads_by_others"], "personal_by_others": data["personal_by_others"],
                    "admin_without_workflow": 0, "incident_grants": 0},
        "days": days, "who": who, "identities": sorted(identities),
        "total": sum(r["count"] + r["denied"] for r in readers),
        "readers": readers,
        "top_memories": [{"id": str(node.id), "stub": stub(node), "scope": node.scope, "count": count}
                         for node, count in data["top"] if node is not None],
        "events": [{
            "id": e.id, "timestamp": e.timestamp, "event_type": e.event_type, "actor_id": e.actor_id,
            "driver_id": e.driver_id, "decision": e.decision, "memory_id": str(e.memory_id), "memory_stub": stub(node),
            "yours": e.actor_id in identities, "break_glass": False,
        } for e, node in data["events"]],
    }


@router.get("/api/audit/event-types")
async def audit_event_types(access: AccessDep):
    """Every event type MemoryHub writes. Names only, the same for every viewer."""
    return {"items": catalogue()}


@router.get("/api/audit")
async def my_activity(db: DbDep, access: AccessDep, days: Days = 30,
                      event_type: Annotated[list[str] | None, Query()] = None,
                      decision: Literal["allowed", "denied"] | None = None, page: Page = 1, per_page: PerPage = 50):
    _people_only(access)
    policy = await user_prefs.tenant_policy(db, access.principal.tenant_id)
    # The tenant's summary retention is the hard upper bound for personal
    # activity. A client cannot extend the audit window with a query parameter.
    days = min(days, policy["audit"]["retention"]["summary_days"])
    data = await audit_queries.activity(db, access, days=days, event_types=event_type, decision=decision,
                                        page=page, per_page=per_page)
    ids = {e.memory_id for e in data["items"] if e.memory_id}
    nodes = {n.id: n for n in await memory_queries.memory_rows(db, ids, access.principal.tenant_id)} if ids else {}
    items = []
    for event in data["items"]:
        node = nodes.get(event.memory_id)
        items.append(_event(access, event, node if node is not None and access.can_read(node) else None))
    return {
        "items": items, "total": data["total"], "page": page, "per_page": data["per_page"],
        "event_types": data["event_types"],
        "operations": {t: _label(t) for t in data["event_types"]},
        "denied_total": data["denied_total"], "origin_counts": None, "hidden_user_operations": 0,
        "by_actor": data["by_actor"], "other_actor_events": data["other_actor_events"],
        "retention_days": days,
    }
