"""Knowledge documents, context packs and personal Dreaming runs.

Revision ID: 036_knowledge_dreaming
Revises: 035_user_preferences
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "036_knowledge_dreaming"
down_revision = "035_user_preferences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "knowledge_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("owner_id", sa.String(255), nullable=False),
        sa.Column("project_id", sa.String(255), nullable=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("mime", sa.String(100), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_knowledge_documents_tenant_owner", "knowledge_documents", ["tenant_id", "owner_id"])
    op.create_table(
        "knowledge_document_revisions",
        sa.Column(
            "document_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("knowledge_documents.id", ondelete="CASCADE"), primary_key=True,
        ),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "context_packs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("owner_id", sa.String(255), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("pinned", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("queries", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("token_budget", sa.Integer(), nullable=False, server_default="4000"),
        sa.Column("visibility", sa.String(20), nullable=False, server_default="private"),
        sa.Column("project_id", sa.String(255), nullable=True),
        sa.Column("agents", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_context_packs_tenant_owner", "context_packs", ["tenant_id", "owner_id"])
    op.create_table(
        "dream_schedules",
        sa.Column("tenant_id", sa.String(255), primary_key=True),
        sa.Column("user_id", sa.String(255), primary_key=True),
        sa.Column("values", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("next_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "dream_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("trigger", sa.String(20), nullable=False),
        sa.Column("reviewed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("insights", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_dream_runs_tenant_user_started", "dream_runs", ["tenant_id", "user_id", "started_at"])


def downgrade() -> None:
    op.drop_index("ix_dream_runs_tenant_user_started", table_name="dream_runs")
    op.drop_table("dream_runs")
    op.drop_table("dream_schedules")
    op.drop_index("ix_context_packs_tenant_owner", table_name="context_packs")
    op.drop_table("context_packs")
    op.drop_table("knowledge_document_revisions")
    op.drop_index("ix_knowledge_documents_tenant_owner", table_name="knowledge_documents")
    op.drop_table("knowledge_documents")
