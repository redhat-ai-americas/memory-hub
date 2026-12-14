"""Requests a person submits for someone else to decide (C2).

Revision ID: 034_requests
Revises: 033_ui_agent_owners
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "034_requests"
down_revision = "033_ui_agent_owners"
branch_labels = None
depends_on = None

KINDS = "'promotion', 'shared_knowledge', 'project_access', 'restore', 'hard_delete'"


def upgrade() -> None:
    op.create_table(
        "review_requests",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuid_generate_v4()")),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default=sa.text("'open'")),
        sa.Column("outcome", sa.String(16), nullable=True),
        sa.Column("requested_by", sa.String(255), nullable=False),
        sa.Column("requested_via", sa.String(32), nullable=False, server_default=sa.text("'dashboard'")),
        sa.Column("memory_id", UUID(as_uuid=True), sa.ForeignKey("memory_nodes.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("memory_scope", sa.String(50), nullable=True),
        sa.Column("memory_scope_id", sa.String(255), nullable=True),
        sa.Column("memory_owner_id", sa.String(255), nullable=True),
        sa.Column("target_scope", sa.String(50), nullable=True),
        sa.Column("target_scope_id", sa.String(255), nullable=True),
        sa.Column("project_id", sa.String(255), nullable=True),
        sa.Column("project_role", sa.String(50), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("dedupe_key", sa.String(512), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("decided_by", sa.String(255), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"kind IN ({KINDS})", name="ck_review_requests_kind"),
        sa.CheckConstraint("state IN ('open', 'decided', 'withdrawn')", name="ck_review_requests_state"),
        sa.CheckConstraint(
            "(state = 'decided' AND outcome IN ('approved', 'rejected') AND decided_by IS NOT NULL "
            "AND decided_at IS NOT NULL) OR (state <> 'decided' AND outcome IS NULL)",
            name="ck_review_requests_decision",
        ),
        sa.CheckConstraint("(state = 'withdrawn') = (withdrawn_at IS NOT NULL)", name="ck_review_requests_withdrawn"),
    )
    op.create_index(
        "uq_review_requests_open", "review_requests", ["tenant_id", "requested_by", "kind", "dedupe_key"],
        unique=True, postgresql_where=sa.text("state = 'open'"),
    )
    op.create_index("ix_review_requests_requester", "review_requests", ["tenant_id", "requested_by", "created_at"])
    op.create_index("ix_review_requests_queue", "review_requests", ["tenant_id", "state", "kind", "created_at"])
    op.create_index("ix_review_requests_memory", "review_requests", ["memory_id"])


def downgrade() -> None:
    op.drop_index("ix_review_requests_memory", table_name="review_requests")
    op.drop_index("ix_review_requests_queue", table_name="review_requests")
    op.drop_index("ix_review_requests_requester", table_name="review_requests")
    op.drop_index("uq_review_requests_open", table_name="review_requests")
    op.drop_table("review_requests")
