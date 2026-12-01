"""Periodic BFF trigger for Core Dreaming jobs; Core owns locking and decisions."""

import asyncio
import logging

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
            _admins, users = settings.human_access()
            if settings.ui_auth_mode == "local":
                users = users | {settings.ui_local_user}
            try:
                factory = _get_session_factory(settings)
                async with factory() as db:
                    await run_due(db, allowed_users=users,
                                  embedding=_cached_embedding_service(settings.embedding_url))
            except Exception:
                logger.exception("Dreaming schedule poll failed")
            await asyncio.sleep(60)


dream_scheduler = DreamScheduler()
