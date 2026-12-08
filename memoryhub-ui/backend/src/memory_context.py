"""The memory page: one memory with its versions, branches and neighbours.

Visibility, redaction and the actions offered are decided in Core
(``memoryhub_core.services.memory_views``); this adapter maps errors only.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from memoryhub_core.services import memory_views
from memoryhub_core.services.audit import record_event
from memoryhub_core.services.exceptions import MemoryNotFoundError
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import AccessDep
from src.database import get_db

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]


@router.get("/api/memory/{memory_id}/context")
async def memory_context(memory_id: uuid.UUID, db: DbDep, access: AccessDep):
    try:
        detail = await memory_views.memory_detail(db, access, memory_id)
    except MemoryNotFoundError:
        raise HTTPException(status_code=404, detail="Memory not found") from None
    memory = detail["memory"]
    await record_event(db, event_type="memory.read", actor_id=access.principal.username,
                       driver_id=access.principal.username, scope=memory["scope"],
                       owner_id=memory["owner_id"], memory_id=memory_id, decision="allowed",
                       tenant_id=access.principal.tenant_id, metadata={"origin": "dashboard"})
    await db.commit()
    return detail


@router.get("/api/memory/{memory_id}/versions")
async def memory_versions(
    memory_id: uuid.UUID,
    db: DbDep,
    access: AccessDep,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=memory_views.MAX_VERSIONS),
):
    """Paged version chain with weight and writer per version."""
    try:
        return await memory_views.memory_versions(db, access, memory_id, offset=offset, limit=limit)
    except MemoryNotFoundError:
        raise HTTPException(status_code=404, detail="Memory not found") from None


@router.get("/api/memory/{memory_id}/source")
async def memory_source(memory_id: uuid.UUID, db: DbDep, access: AccessDep):
    """Return recorded provenance without constructing a second visibility policy."""
    try:
        return await memory_views.memory_source(db, access, memory_id)
    except MemoryNotFoundError:
        raise HTTPException(status_code=404, detail="Memory not found") from None
