"""Preferences, tenant settings and notifications over HTTP.

Thin routes over ``memoryhub_core.services.user_prefs`` (validation, the
effective preferences and tenant defaults, audited changes) and
``memoryhub_core.queries.notifications`` (the feed, read from audit events).
Nothing here builds SQL or decides who may do what.

- ``GET/PATCH /api/me/prefs``: the viewer's preferences (users only). The
  same values reach their agents through MCP ``write_memory`` and Dreaming.
- ``GET /api/me/export``: the viewer's personal memories as JSONL (users only).
- ``GET /api/notifications``: the viewer's notifications and unread count.
- ``POST /api/notifications/read``: mark the feed read up to now (or ``until``).
- ``GET/PATCH /api/admin/settings``: tenant settings (platform admins only).
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from memoryhub_core.queries import memories as memory_queries
from memoryhub_core.queries import notifications as notification_queries
from memoryhub_core.services import user_prefs
from memoryhub_core.services.user_prefs import PreferenceError, SettingsForbiddenError
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import Access, AccessDep
from src.config import Settings, get_settings
from src.database import get_db

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
Patch = Annotated[dict[str, Any], Body()]


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, SettingsForbiddenError | PermissionError):
        return HTTPException(status_code=403, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


def _profile() -> dict:
    return {
        "schema": user_prefs.BEHAVIOR_SCHEMA,
        "templates": {name: user_prefs.template_behavior(name) for name in user_prefs.TEMPLATES},
        "categories": list(user_prefs.CATEGORIES),
        "excludes": list(user_prefs.EXCLUDES),
        "choices": {key: list(values) for key, values in user_prefs.CHOICES.items()},
        # Applied by MCP write_memory to the person's agents; the rest is recorded intent.
        "enforced": list(user_prefs.PROFILE_ENFORCED),
    }


async def _prefs_body(db: AsyncSession, access: Access, view: user_prefs.PrefsView) -> dict:
    prefs = {key: value for key, value in view.prefs.items() if key != "behavior"}
    return {
        "prefs": {**prefs, "behavior": view.behavior},
        "behavior_history": view.behavior_history,
        "saved": view.saved,
        "profile": _profile(),
        "account": {
            "username": access.principal.username,
            "role": access.principal.role,
            "agents": sorted(access.agents),
            "projects": sorted(access.human_projects),
            "roles": sorted(access.human_roles),
            "own_memories": await memory_queries.personal_count(db, access),
        },
    }


@router.get("/api/me/prefs")
async def get_my_prefs(db: DbDep, access: AccessDep):
    try:
        view = await user_prefs.get_my_prefs(db, access)
    except SettingsForbiddenError as exc:
        raise _http(exc) from exc
    return await _prefs_body(db, access, view)


@router.patch("/api/me/prefs")
async def patch_my_prefs(db: DbDep, access: AccessDep, patch: Patch):
    try:
        view = await user_prefs.update_my_prefs(db, access, patch)
    except (PreferenceError, SettingsForbiddenError) as exc:
        await db.rollback()
        raise _http(exc) from exc
    await db.commit()
    return await _prefs_body(db, access, view)


@router.get("/api/me/export")
async def export_my_memories(db: DbDep, access: AccessDep):
    """Personal memories only: user scope, owned by the viewer or their agents."""
    if access.principal.role != "user":
        raise HTTPException(status_code=403, detail="Personal export is for people, not platform admins")

    async def lines():
        async for rows in memory_queries.personal_export(db, access):
            for node in rows:
                yield json.dumps({
                    "id": str(node.id), "logical_id": str(node.logical_id), "scope": node.scope,
                    "owner_id": node.owner_id, "content": node.content, "stub": node.stub,
                    "weight": node.weight, "version": node.version, "domains": node.domains or [],
                    "metadata": node.metadata_, "created_at": node.created_at.isoformat(),
                    "updated_at": node.updated_at.isoformat(),
                    "content_truncated": node.storage_type == "s3",
                }, ensure_ascii=False) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="memoryhub-my-memories.jsonl"',
                                      "Cache-Control": "no-store"})


async def _feed(db: AsyncSession, access: Access, limit: int) -> dict:
    tenant, _ = await user_prefs.tenant_values(db, access.principal.tenant_id)
    view = await user_prefs.load_prefs(db, access.principal.tenant_id, access.principal.username)
    return await notification_queries.feed(db, access, seen_at=view.notifications_seen_at,
                                           notify_review_reads=tenant["governance"]["notify_review_reads"],
                                           limit=limit)


@router.get("/api/notifications")
async def get_notifications(db: DbDep, access: AccessDep,
                            limit: Annotated[int, Query(ge=1, le=notification_queries.MAX_ITEMS)] = 20):
    return await _feed(db, access, limit)


@router.post("/api/notifications/read")
async def mark_notifications_read(db: DbDep, access: AccessDep,
                                  body: Annotated[dict[str, Any] | None, Body()] = None):
    until = None
    if body and body.get("until"):
        try:
            until = datetime.fromisoformat(str(body["until"]))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="until must be an ISO 8601 timestamp") from exc
        if until.tzinfo is None:
            raise HTTPException(status_code=422, detail="until must include a time zone")
    await user_prefs.mark_notifications_seen(db, access, until)
    await db.commit()
    feed = await _feed(db, access, 1)
    return {"seen_at": feed["seen_at"], "unread": feed["unread"]}


def _settings_body(values: dict, row, settings: Settings, tenant_id: str) -> dict:
    return {
        "values": values,
        "meta": {
            "updated_at": row.updated_at.isoformat() if row is not None and row.values else None,
            "updated_by": row.updated_by if row is not None and row.values else None,
            "persisted": row is not None and bool(row.values),
        },
        # Set by the deployment; shown, not edited here.
        "platform": {"tenant_id": tenant_id, "mcp_public_url": settings.public_mcp_url,
                     "auth_url": settings.public_auth_url},
        # Deployment-owned endpoints and model URLs are intentionally read-only.
        # The tenant document contains only policies; secrets and infrastructure
        # configuration stay outside the Core settings store.
        "models": {
            "embedding": {"url": settings.embedding_url or None},
            "reranker": {"url": None},
        },
        "mcp": {
            "public_url": settings.public_mcp_url,
            "internal_url": settings.mcp_server_url,
        },
        "tenant": {
            "tenant_id": tenant_id,
            "auth_url": settings.public_auth_url,
            "cluster_domain": None,
        },
    }


@router.get("/api/admin/quota-usage")
async def quota_usage(db: DbDep, access: AccessDep):
    try:
        return await user_prefs.tenant_quota_usage(db, access)
    except SettingsForbiddenError as exc:
        raise _http(exc) from None


@router.get("/api/settings")
@router.get("/api/admin/settings")
async def get_tenant_settings(db: DbDep, access: AccessDep, settings: SettingsDep):
    try:
        values, row = await user_prefs.get_tenant_settings(db, access)
    except SettingsForbiddenError as exc:
        raise _http(exc) from exc
    return _settings_body(values, row, settings, access.principal.tenant_id)


@router.patch("/api/settings")
@router.patch("/api/admin/settings")
async def patch_tenant_settings(db: DbDep, access: AccessDep, settings: SettingsDep, patch: Patch):
    try:
        values, row = await user_prefs.update_tenant_settings(db, access, patch)
    except (PreferenceError, SettingsForbiddenError) as exc:
        await db.rollback()
        raise _http(exc) from exc
    await db.commit()
    return _settings_body(values, row, settings, access.principal.tenant_id)
