"""Store single-use SSO dashboard invitations.

Revision ID: 039_dashboard_invites
Revises: 038_human_identities
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "039_dashboard_invites"
down_revision = "038_human_identities"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_invites",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("target_username", sa.String(255), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_by", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default=sa.text("'open'")),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("state IN ('open', 'claiming', 'accepted', 'revoked')", name="ck_dashboard_invites_state"),
    )
    op.create_index("ix_dashboard_invites_tenant_time", "dashboard_invites", ["tenant_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_dashboard_invites_tenant_time", table_name="dashboard_invites")
    op.drop_table("dashboard_invites")
