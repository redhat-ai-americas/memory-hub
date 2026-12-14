"""Persist retrieval checks, numeric search runs and background jobs.

Revision ID: 042_retrieval_operations
Revises: 041_knowledge_dreaming
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

from alembic import op

revision = "042_retrieval_operations"
down_revision = "041_knowledge_dreaming"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "saved_retrieval_queries",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("owner_id", sa.String(255), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("visibility", sa.String(16), nullable=False),
        sa.Column("project_id", sa.String(255)),
        sa.Column("request", JSONB, nullable=False),
        sa.Column("options", JSONB, nullable=False),
        sa.Column("expected_ids", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("visibility IN ('private', 'project')", name="ck_saved_retrieval_visibility"),
        sa.CheckConstraint("(visibility = 'project') = (project_id IS NOT NULL)", name="ck_saved_retrieval_project"),
    )
    op.create_index("ix_saved_retrieval_tenant_owner", "saved_retrieval_queries", ["tenant_id", "owner_id"])
    op.create_index("ix_saved_retrieval_tenant_project", "saved_retrieval_queries", ["tenant_id", "project_id"])
    op.create_table(
        "background_jobs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("owner_id", sa.String(255), nullable=False),
        sa.Column("actor_kind", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("trigger", sa.String(32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Float),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("correlation_id", UUID(as_uuid=True), nullable=False),
        sa.Column("retry_of", UUID(as_uuid=True), sa.ForeignKey("background_jobs.id", ondelete="SET NULL")),
        sa.Column("error_code", sa.String(64)),
        sa.Column("retryable", sa.Boolean, nullable=False),
        sa.Column("detail", JSONB, nullable=False),
        sa.CheckConstraint("status IN ('running', 'ok', 'failed')", name="ck_background_job_status"),
        sa.CheckConstraint("actor_kind IN ('human', 'service')", name="ck_background_job_actor_kind"),
    )
    op.create_index("ix_background_job_tenant_owner_time", "background_jobs", ["tenant_id", "owner_id", "started_at"])
    op.create_index("ix_background_job_tenant_kind_time", "background_jobs", ["tenant_id", "kind", "started_at"])
    op.create_table(
        "retrieval_check_runs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("owner_id", sa.String(255), nullable=False),
        sa.Column("visibility", sa.String(16), nullable=False),
        sa.Column("project_id", sa.String(255)),
        sa.Column("job_id", UUID(as_uuid=True), sa.ForeignKey("background_jobs.id", ondelete="SET NULL")),
        sa.Column("trigger", sa.String(32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("duration_ms", sa.Float, nullable=False),
        sa.Column("summary", JSONB, nullable=False),
        sa.Column("results", JSONB, nullable=False),
    )
    op.create_index(
        "ix_retrieval_check_runs_tenant_owner_time", "retrieval_check_runs", ["tenant_id", "owner_id", "started_at"]
    )
    op.create_table(
        "search_run_samples",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("owner_id", sa.String(255), nullable=False),
        sa.Column("actor_kind", sa.String(16), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("retrieval", sa.String(16), nullable=False),
        sa.Column("rerank", sa.String(32), nullable=False),
        sa.Column("total_ms", sa.Float, nullable=False),
        sa.Column("stages_ms", JSONB, nullable=False),
        sa.Column("cuts", JSONB, nullable=False),
        sa.Column("matched", sa.Integer, nullable=False),
        sa.Column("returned", sa.Integer, nullable=False),
        sa.Column("tokens", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("actor_kind IN ('human', 'service')", name="ck_search_sample_actor_kind"),
    )
    op.create_index("ix_search_sample_tenant_owner_time", "search_run_samples", ["tenant_id", "owner_id", "created_at"])
    op.create_index(
        "ix_search_sample_tenant_kind_time", "search_run_samples", ["tenant_id", "actor_kind", "created_at"]
    )


def downgrade() -> None:
    op.drop_table("search_run_samples")
    op.drop_table("retrieval_check_runs")
    op.drop_table("background_jobs")
    op.drop_table("saved_retrieval_queries")
