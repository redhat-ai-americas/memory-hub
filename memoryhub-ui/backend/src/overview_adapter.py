"""Thin dashboard overview over Core's shared memory and audit visibility."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from memoryhub_core.queries import admin_audit, summaries
from memoryhub_core.queries import audit as audit_queries
from memoryhub_core.queries import overview as overview_queries
from memoryhub_core.services import user_prefs
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import AccessDep
from src.database import get_db

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]


@router.get("/api/overview")
async def overview(db: DbDep, access: AccessDep, days: Annotated[int, Query(ge=1, le=30)] = 7,
                   period: Annotated[str | None, Query()] = None):
    if period is not None and period not in overview_queries.ACTIVITY_WINDOWS:
        raise HTTPException(status_code=422, detail="Invalid activity period")
    if period is None and days not in (1, 7, 30):
        raise HTTPException(status_code=422, detail="Days must be 1, 7 or 30")
    policy = await user_prefs.tenant_policy(db, access.principal.tenant_id)
    retention = policy["audit"]["retention"]["summary_days"]
    trend = await overview_queries.memory_trend(db, access)
    activity = await overview_queries.activity_trend(db, access, days=days, period=period,
                                                     retention_days=retention)
    categories = await overview_queries.categories(db, access)
    _, scope_rows, _ = await summaries.memory_statistics(db, access)
    usage = (await audit_queries.usage_summary(db, access, days=30)
             if access.principal.role == "user" else await audit_queries.service_usage_summary(db, access, days=30))
    if usage is not None:
        usage.pop("skipped_most", None)
    is_admin = access.principal.role == "admin"
    actors = (await overview_queries.actor_activity(db, access, period=period or f"{days}d",
                                                     retention_days=retention) if is_admin else [])
    blocked = await overview_queries.policy_blocks(db, access, retention_days=retention) if is_admin else None
    recent = []
    service_identities = None
    if is_admin:
        page = await admin_audit.events(db, access, days=7, retention_days=retention, per_page=5)
        recent = [{"id": e.id, "timestamp": e.timestamp, "event_type": e.event_type,
                   "actor_id": e.actor_id, "scope": e.scope, "memory_id": str(e.memory_id) if e.memory_id else None,
                   "decision": e.decision} for e in page["items"]]
        service_identities = len(await admin_audit.actors(db, access))
    else:
        recent = await overview_queries.personal_recent(db, access, retention_days=retention)
    return {
        "range_days": days,
        "visibility": "own" if access.principal.role == "user" else "service_and_self",
        "memories": trend,
        "scopes": [{"scope": scope, "count": count} for scope, count in scope_rows],
        "categories": categories["items"],
        "category_assignments_total": categories["assignments_total"],
        "category_names_total": categories["names_total"],
        "activity": activity["activity"],
        "activity_bucket_seconds": activity["bucket_seconds"],
        "activity_period": period or f"{days}d",
        "searches": {"last_24h": activity["searches_24h"]},
        "agent_usage": usage,
        "actor_activity": actors,
        "recent": recent,
        "service_identities": service_identities,
        "my_agents": len(access.agents) if not is_admin else None,
        "policy_blocks_7d": blocked,
    }
