"""Thin dashboard overview over Core's shared memory and audit visibility."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from memoryhub_core.queries import audit as audit_queries
from memoryhub_core.queries import overview as overview_queries
from memoryhub_core.queries import summaries
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import AccessDep
from src.database import get_db

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]


@router.get("/api/overview")
async def overview(db: DbDep, access: AccessDep, days: Annotated[int, Query(ge=1, le=30)] = 7):
    if days not in (1, 7, 30):
        raise HTTPException(status_code=422, detail="Days must be 1, 7 or 30")
    trend = await overview_queries.memory_trend(db, access)
    activity = await overview_queries.activity_trend(db, access, days=days)
    categories = await overview_queries.categories(db, access)
    _, scope_rows, _ = await summaries.memory_statistics(db, access)
    usage = (await audit_queries.usage_summary(db, access, days=30)
             if access.principal.role == "user" else None)
    if usage is not None:
        usage.pop("skipped_most", None)
    return {
        "range_days": days,
        "visibility": "own" if access.principal.role == "user" else "service_and_self",
        "memories": trend,
        "scopes": [{"scope": scope, "count": count} for scope, count in scope_rows],
        "categories": categories,
        "activity": activity["activity"],
        "searches": {"last_24h": activity["searches_24h"]},
        "agent_usage": usage,
    }
