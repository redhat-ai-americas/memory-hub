"""Per-person preferences and tenant defaults.

Revision ID: 040_user_preferences
Revises: 039_dashboard_invites

Before this lands, ``down_revision`` is set to the single head of ``main``
(``alembic heads`` must show one head).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "040_user_preferences"
down_revision = "039_dashboard_invites"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memoryhub_user_preferences",
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("prefs", postgresql.JSONB(), nullable=True),
        sa.Column("behavior_revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("behavior_history", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("behavior_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notifications_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("tenant_id", "user_id"),
    )
    op.create_table(
        "memoryhub_tenant_settings",
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("values", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("updated_by", sa.String(255), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("tenant_id"),
    )
    # The notification feed reads a person's events newest first.
    op.create_index("ix_audit_log_tenant_owner_time", "audit_log", ["tenant_id", "owner_id", sa.text("timestamp DESC")])


def downgrade() -> None:
    op.drop_index("ix_audit_log_tenant_owner_time", table_name="audit_log")
    op.drop_table("memoryhub_tenant_settings")
    op.drop_table("memoryhub_user_preferences")
