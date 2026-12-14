"""Independent component probes for the tenant overview."""

from __future__ import annotations

import asyncio
import time
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from memoryhub_core.queries import retrieval_ops as operations_queries
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import AccessDep
from src.config import Settings, get_settings
from src.database import get_db
from src.search_adapter import _probe, get_search_embedding, get_search_reranker

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
EmbeddingDep = Annotated[Any, Depends(get_search_embedding)]
RerankerDep = Annotated[Any, Depends(get_search_reranker)]


def _item(key: str, name: str, status: str, detail: str | None = None,
          latency_ms: float | None = None) -> dict:
    return {"key": key, "name": name, "status": status,
            "detail": detail, "latency_ms": latency_ms}


async def _http_component(key: str, name: str, url: str) -> dict:
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            response = await client.get(url)
        available = response.status_code < 500
    except httpx.HTTPError:
        available = False
    return _item(key, name, "healthy" if available else "down",
                 latency_ms=round((time.monotonic() - started) * 1000, 1))


async def _model_component(key: str, name: str, configured: bool, call) -> dict:
    if not configured:
        return _item(key, name, "not_configured")
    result = await _probe(call)
    return _item(key, name, "healthy" if result["available"] else "down",
                 latency_ms=result["latency_ms"])


@router.get("/api/operations/component-health")
async def component_health(db: DbDep, access: AccessDep, settings: SettingsDep,
                           embedding: EmbeddingDep, reranker: RerankerDep):
    """Show each probe separately; one failing service cannot hide the others."""
    if access.principal.role != "admin":
        raise HTTPException(status_code=403, detail="Admin required")
    started = time.monotonic()
    try:
        await operations_queries.database_ready(db)
    except Exception:  # A broken connection must still render remote components.
        database = _item("database", "Dashboard database", "down")
        jobs = _item("jobs", "Background jobs", "down", "Database unavailable")
    else:
        database = _item("database", "Dashboard database", "healthy",
                         latency_ms=round((time.monotonic() - started) * 1000, 1))
        try:
            summary = await operations_queries.job_health(db, access)
            status = ("down" if summary["stale"] else "degraded" if summary["failed"]
                      else "healthy" if summary["total"] else "idle")
            jobs = _item("jobs", "Background jobs", status,
                         f'{summary["failed"]} failed, {summary["stale"]} stuck in the visible operational sample')
        except Exception:
            jobs = _item("jobs", "Background jobs", "down", "Job status unavailable")
    mcp, auth, emb, rer = await asyncio.gather(
        _http_component("mcp", "MCP", settings.mcp_server_url),
        _http_component("auth", "Auth service", f'{settings.auth_service_url.rstrip("/")}/healthz'),
        _model_component("embedding", "Embedding", bool(settings.embedding_url),
                         lambda: embedding.embed("health check")),
        _model_component("reranker", "Reranker", reranker is not None,
                         lambda: reranker.rerank("health check", ["health check"])),
    )
    return {"items": [database, mcp, auth, emb, rer, jobs]}
