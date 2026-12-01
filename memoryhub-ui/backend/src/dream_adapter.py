"""Thin dashboard adapter for personal Dreaming reviews."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from memoryhub_core.services import dream_insights
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import AccessDep
from src.core_errors import invoke_core
from src.database import get_db
from src.human_adapters import EmbeddingDep

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]


class DreamSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schedule: Literal["nightly", "weekly", "off"] | None = None
    window: str | None = Field(default=None, max_length=5)
    auto: dict[str, bool] | None = None
    kinds: dict[str, bool] | None = None


class InsightDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["accept", "dismiss"]
    content: str | None = Field(default=None, min_length=1, max_length=100_000)


@router.get("/api/dreams")
async def dreams(db: DbDep, access: AccessDep):
    return await invoke_core(dream_insights.list_runs, db, access)


@router.post("/api/dreams/run")
async def dream_now(db: DbDep, access: AccessDep, embedding: EmbeddingDep,
                    trigger: Literal["manual", "scheduled"] = "manual"):
    return await invoke_core(dream_insights.run_now, db, access, trigger=trigger, embedding=embedding)


@router.put("/api/dreams/settings")
async def dream_settings(body: DreamSettingsUpdate, db: DbDep, access: AccessDep):
    return await invoke_core(dream_insights.save_settings, db, access, body.model_dump(exclude_unset=True))


@router.post("/api/dreams/{run_id}/insights/{insight_id}")
async def decide_dream_insight(run_id: uuid.UUID, insight_id: uuid.UUID, body: InsightDecision,
                               db: DbDep, access: AccessDep, embedding: EmbeddingDep):
    return await invoke_core(dream_insights.decide_insight, db, access, run_id, insight_id,
                             decision=body.decision, embedding=embedding, content=body.content)
