"""Owner-controlled invitations to propose publishing personal memories.

Revision ID: 034a_personal_sharing
Revises: 034_requests
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "034a_personal_sharing"
down_revision = "034_requests"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "personal_sharing_preferences",
        sa.Column("tenant_id", sa.String(255), primary_key=True),
        sa.Column("owner_id", sa.String(255), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_table(
        "personal_promotion_invitations",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("memory_id", UUID(as_uuid=True), sa.ForeignKey("memory_nodes.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("owner_id", sa.String(255), nullable=False),
        sa.Column("recipient_id", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_personal_promotion_invitations_recipient", "personal_promotion_invitations",
                    ["tenant_id", "recipient_id", "memory_id"])
    op.create_index("uq_personal_promotion_invitations_active", "personal_promotion_invitations",
                    ["tenant_id", "memory_id", "recipient_id"], unique=True,
                    postgresql_where=sa.text("revoked_at IS NULL"))


def downgrade() -> None:
    op.drop_index("uq_personal_promotion_invitations_active", table_name="personal_promotion_invitations")
    op.drop_index("ix_personal_promotion_invitations_recipient", table_name="personal_promotion_invitations")
    op.drop_table("personal_promotion_invitations")
    op.drop_table("personal_sharing_preferences")
