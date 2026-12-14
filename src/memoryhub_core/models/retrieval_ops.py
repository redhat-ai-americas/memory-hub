"""Saved retrieval checks, numeric search telemetry and background job history."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from memoryhub_core.models.base import Base

_JSON = JSON().with_variant(JSONB(), "postgresql")


class SavedRetrievalQuery(Base):
    __tablename__ = "saved_retrieval_queries"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    surface: Mapped[str] = mapped_column(String(16), nullable=False, default="search")
    visibility: Mapped[str] = mapped_column(String(16), nullable=False, default="private")
    project_id: Mapped[str | None] = mapped_column(String(255))
    request: Mapped[dict] = mapped_column(_JSON, nullable=False)
    options: Mapped[dict] = mapped_column(_JSON, nullable=False)
    expected_ids: Mapped[list] = mapped_column(_JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        CheckConstraint("surface IN ('search', 'browse')", name="ck_saved_retrieval_surface"),
        CheckConstraint("visibility IN ('private', 'project')", name="ck_saved_retrieval_visibility"),
        CheckConstraint("(visibility = 'project') = (project_id IS NOT NULL)", name="ck_saved_retrieval_project"),
        Index("ix_saved_retrieval_tenant_owner", "tenant_id", "owner_id"),
        Index("ix_saved_retrieval_tenant_project", "tenant_id", "project_id"),
    )


class RetrievalCheckRun(Base):
    __tablename__ = "retrieval_check_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(255), nullable=False)
    visibility: Mapped[str] = mapped_column(String(16), nullable=False)
    project_id: Mapped[str | None] = mapped_column(String(255))
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("background_jobs.id", ondelete="SET NULL")
    )
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False)
    summary: Mapped[dict] = mapped_column(_JSON, nullable=False)
    results: Mapped[list] = mapped_column(_JSON, nullable=False)

    __table_args__ = (Index("ix_retrieval_check_runs_tenant_owner_time", "tenant_id", "owner_id", "started_at"),)


class SearchRunSample(Base):
    __tablename__ = "search_run_samples"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(255), nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    retrieval: Mapped[str] = mapped_column(String(16), nullable=False)
    rerank: Mapped[str] = mapped_column(String(32), nullable=False)
    total_ms: Mapped[float] = mapped_column(Float, nullable=False)
    stages_ms: Mapped[dict] = mapped_column(_JSON, nullable=False)
    cuts: Mapped[dict] = mapped_column(_JSON, nullable=False)
    matched: Mapped[int] = mapped_column(Integer, nullable=False)
    returned: Mapped[int] = mapped_column(Integer, nullable=False)
    tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("actor_kind IN ('human', 'service')", name="ck_search_sample_actor_kind"),
        Index("ix_search_sample_tenant_owner_time", "tenant_id", "owner_id", "created_at"),
        Index("ix_search_sample_tenant_kind_time", "tenant_id", "actor_kind", "created_at"),
    )


class BackgroundJob(Base):
    __tablename__ = "background_jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(255), nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float | None] = mapped_column(Float)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    correlation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, default=uuid.uuid4)
    retry_of: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("background_jobs.id", ondelete="SET NULL")
    )
    error_code: Mapped[str | None] = mapped_column(String(64))
    retryable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    detail: Mapped[dict] = mapped_column(_JSON, nullable=False, default=dict)

    __table_args__ = (
        CheckConstraint("status IN ('running', 'ok', 'failed')", name="ck_background_job_status"),
        CheckConstraint("actor_kind IN ('human', 'service')", name="ck_background_job_actor_kind"),
        Index("ix_background_job_tenant_owner_time", "tenant_id", "owner_id", "started_at"),
        Index("ix_background_job_tenant_kind_time", "tenant_id", "kind", "started_at"),
    )
