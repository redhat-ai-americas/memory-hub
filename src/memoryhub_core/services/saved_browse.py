"""Private saved Memory browser filters over the shared saved-query store."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.retrieval_ops import SavedRetrievalQuery
from memoryhub_core.queries import retrieval_ops as saved_queries
from memoryhub_core.services.audit import stage_event


class BrowseFilters(BaseModel):
    """The persisted subset of the browser's public filter contract."""

    model_config = ConfigDict(extra="forbid")

    tab: Literal["current", "all", "quarantined", "deleted"] = "current"
    q: str | None = Field(default=None, max_length=8000)
    mode: Literal["semantic", "text", "metadata"] = "text"
    scope: list[str] | None = Field(default=None, max_length=20)
    actor: list[str] | None = Field(default=None, max_length=20)
    project: str | None = Field(default=None, max_length=255)
    domain: list[str] | None = Field(default=None, max_length=20)
    min_weight: float | None = Field(default=None, ge=0, le=1)
    max_weight: float | None = Field(default=None, ge=0, le=1)
    created_from: date | None = None
    created_to: date | None = None
    branch_type: str | None = Field(default=None, max_length=50)
    flag: list[Literal["contradicted", "has_branches"]] | None = Field(default=None, max_length=2)
    entity: uuid.UUID | None = None
    sort: Literal["updated", "created", "weight", "relevance"] = "updated"
    order: Literal["asc", "desc"] = "desc"


class BrowseQueryNotFoundError(LookupError):
    """No saved browser query is visible under this principal."""


def _validate(access: Access, filters: BrowseFilters) -> None:
    if access.principal.role == "admin" and filters.actor:
        raise PermissionError("Per-person filters are unavailable to admins")
    if access.principal.role == "user" and filters.tab in {"quarantined", "deleted"}:
        raise PermissionError("Memory state forbidden")
    if filters.min_weight is not None and filters.max_weight is not None and filters.min_weight > filters.max_weight:
        raise ValueError("Invalid weight range")


def _event(db: AsyncSession, access: Access, event_type: str, query_id: uuid.UUID) -> None:
    stage_event(
        db,
        actor_id=access.principal.username,
        tenant_id=access.principal.tenant_id,
        event_type=event_type,
        scope="session",
        owner_id=access.principal.username,
        metadata={"query_id": str(query_id)},
    )


def view(row: SavedRetrievalQuery) -> dict:
    return {
        "id": str(row.id),
        "name": row.name,
        "filters": row.request,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


async def list_queries(db: AsyncSession, access: Access) -> list[dict]:
    rows = await saved_queries.checks(db, access, surface="browse")
    return [view(row) for row in rows if row.owner_id == access.principal.username]


async def save_query(
    db: AsyncSession, access: Access, *, name: str, filters: BrowseFilters,
) -> dict:
    if not name.strip():
        raise ValueError("A query name is required")
    _validate(access, filters)
    row = SavedRetrievalQuery(
        id=uuid.uuid4(),
        tenant_id=access.principal.tenant_id,
        owner_id=access.principal.username,
        name=name.strip(),
        surface="browse",
        visibility="private",
        request=filters.model_dump(mode="json", exclude_none=True),
        options={},
        expected_ids=[],
    )
    try:
        db.add(row)
        _event(db, access, "browse.query_saved", row.id)
        await db.commit()
        await db.refresh(row)
        return view(row)
    except Exception:
        await db.rollback()
        raise


async def _owned(db: AsyncSession, access: Access, query_id: uuid.UUID) -> SavedRetrievalQuery:
    row = await saved_queries.check_by_id(db, access, query_id, lock=True, surface="browse")
    if row is None or row.owner_id != access.principal.username:
        raise BrowseQueryNotFoundError(query_id)
    return row


async def rename_query(db: AsyncSession, access: Access, query_id: uuid.UUID, name: str) -> dict:
    if not name.strip():
        raise ValueError("A query name is required")
    try:
        row = await _owned(db, access, query_id)
        row.name = name.strip()
        row.updated_at = datetime.now(UTC)
        _event(db, access, "browse.query_renamed", row.id)
        await db.commit()
        await db.refresh(row)
        return view(row)
    except Exception:
        await db.rollback()
        raise


async def delete_query(db: AsyncSession, access: Access, query_id: uuid.UUID) -> None:
    try:
        row = await _owned(db, access, query_id)
        await db.delete(row)
        _event(db, access, "browse.query_deleted", query_id)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
