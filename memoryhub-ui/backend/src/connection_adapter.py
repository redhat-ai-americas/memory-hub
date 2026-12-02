"""Public setup details and a person's connection-check history.

The dashboard checks deployment configuration, auth-service reachability and
the person's current grants. Host tool discovery and cross-session recall are
reported as not run: they require a check on the actual agent host.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from memoryhub_core.queries import connection_checks
from memoryhub_core.services import connection_checks as check_service
from sqlalchemy.ext.asyncio import AsyncSession

from src import routes as auth_proxy
from src.authorization import Access, AccessDep
from src.config import Settings, get_settings
from src.database import get_db

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
HOST_FORMATS = (
    {"value": "claude-code", "label": "Claude Code", "host_checks_available": False},
    {"value": "agents-md", "label": "AGENTS.md host", "host_checks_available": False},
    {"value": "system-prompt", "label": "System prompt", "host_checks_available": False},
)


def _person(access: Access) -> None:
    if access.principal.role != "user":
        raise HTTPException(status_code=403, detail="Connection checks are personal")


def _configured(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme == "https" and bool(parsed.hostname) and not parsed.hostname.endswith("example.com")


def _check(id_: str, title: str, status: str, explanation: str, next_action: str | None = None) -> dict:
    return {"id": id_, "title": title, "status": status, "category": None, "category_label": None,
            "code": id_, "explanation": explanation, "next_action": next_action,
            "source": "dashboard", "duration_ms": None}


@router.get("/api/connect")
async def connect_info(settings: SettingsDep, access: AccessDep):
    _person(access)
    return {"mcp_url": settings.public_mcp_url, "auth_url": settings.public_auth_url,
            "tenant": access.principal.tenant_id, "agents": sorted(access.agents),
            "projects": sorted(access.human_projects), "formats": HOST_FORMATS}


@router.get("/api/verify")
async def verification_history(db: DbDep, access: AccessDep):
    _person(access)
    return {"schema": "memoryhub.verify/v1",
            "checks": [{"id": key, "title": title} for key, title in (
                ("endpoint", "Public endpoints"), ("auth", "Authentication service"),
                ("identity", "Agent identity"), ("projects", "Project access"),
                ("host_tools", "Host tool discovery"), ("host_recall", "Cross-session recall"))],
            "categories": [], "host_command": None,
            "results": await connection_checks.recent(db, access)}


@router.post("/api/verify/run")
async def run_verification(db: DbDep, settings: SettingsDep, access: AccessDep):
    _person(access)
    now = datetime.now(UTC).isoformat()
    endpoints_ok = _configured(settings.public_mcp_url) and _configured(settings.public_auth_url)
    checks = [
        _check("endpoint", "Public endpoints", "pass" if endpoints_ok else "fail",
               "Public MCP and authentication URLs are configured." if endpoints_ok
               else "A public endpoint is missing or uses a placeholder.",
               "Configure the public MCP and auth URLs for this deployment."),
    ]
    try:
        response = await auth_proxy._admin_request(settings, "GET", "/admin/clients",
                                                   tenant_id=access.principal.tenant_id,
                                                   owner=access.principal.username)
        clients = response.json()
        reachable = isinstance(clients, list)
    except HTTPException:
        reachable, clients = False, []
    checks.append(_check("auth", "Authentication service", "pass" if reachable else "fail",
                         "The authentication service answered." if reachable
                         else "The authentication service did not answer.",
                         "Check the auth service and its admin API." if not reachable else None))
    owned = [c for c in clients if c.get("client_id") in access.agents and c.get("active")]
    checks.append(_check("identity", "Agent identity", "pass" if owned else "warn",
                         "At least one active agent is linked to you." if owned
                         else "No active linked agent was found.",
                         "Register or link an agent." if not owned else None))
    checks.append(_check("projects", "Project access", "pass" if access.human_projects else "warn",
                         "You have project access." if access.human_projects
                         else "No project membership is recorded; personal scope still works.",
                         "Join a project if your agent needs project memories." if not access.human_projects else None))
    checks.extend([
        _check("host_tools", "Host tool discovery", "not_run", "This check must run on the agent host."),
        _check("host_recall", "Cross-session recall", "not_run", "This check must run on the agent host."),
    ])
    counts = Counter(item["status"] for item in checks)
    state = "fail" if counts["fail"] else "warn" if counts["warn"] else "partial" if counts["not_run"] else "pass"
    result = {"id": str(uuid.uuid4()), "created_at": now, "schema": "memoryhub.verify/v1",
              "source": "dashboard", "produced_by": {"tool": "dashboard", "version": None},
              "started_at": now, "finished_at": datetime.now(UTC).isoformat(),
              "context": {"tenant": access.principal.tenant_id, "identity": access.principal.username},
              "checks": checks, "summary": {**{key: counts[key] for key in ("pass", "warn", "fail", "not_run")},
                                        "state": state}}
    check_service.stage_result(db, access, result)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return result
