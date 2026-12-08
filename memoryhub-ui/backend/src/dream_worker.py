"""Periodic BFF trigger for Core Dreaming jobs; Core owns locking and decisions."""

import asyncio
import logging
from urllib.parse import quote

import httpx
from memoryhub_core.services.dream_insights import run_due

from src.config import get_settings
from src.database import _get_session_factory
from src.human_adapters import _cached_embedding_service

logger = logging.getLogger(__name__)


class DreamScheduler:
    def __init__(self):
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        settings = get_settings()
        if not settings.embedding_url:
            logger.info("Dreaming scheduler disabled: embedding service is not configured")
            return
        self._task = asyncio.create_task(self._loop(), name="dashboard-dream-scheduler")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while True:
            settings = get_settings()
            admins, users = settings.human_access()
            users |= admins
            if settings.ui_auth_mode == "local":
                users = users | {settings.ui_local_user}
            try:
                factory = _get_session_factory(settings)
                async with factory() as db:
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        async def eligible(tenant_id: str, username: str) -> bool:
                            if tenant_id != settings.ui_tenant_id:
                                return False
                            response = await client.get(
                                f"{settings.auth_service_url}/admin/people/{quote(username, safe='')}/entitlement",
                                headers={"X-Admin-Key": settings.admin_key},
                                params={"tenant_id": tenant_id},
                            )
                            response.raise_for_status()
                            allowed = response.json().get("allowed")
                            if not isinstance(allowed, bool):
                                raise ValueError("Auth returned an invalid entitlement result")
                            return allowed

                        await run_due(
                            db, allowed_users=users,
                            eligible=eligible if settings.ui_role_source == "openshift-rbac" else None,
                            embedding=_cached_embedding_service(settings.embedding_url),
                        )
            except Exception:
                logger.exception("Dreaming schedule poll failed")
            await asyncio.sleep(60)


dream_scheduler = DreamScheduler()
