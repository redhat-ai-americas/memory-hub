"""Add tenant-policy expiry to API keys.

Revision ID: 003
Revises: 002
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    conn = op.get_bind()
    exists = conn.execute(sa.text(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
        "WHERE table_name = 'oauth_clients' AND column_name = 'api_key_expires_at')"
    )).scalar()
    if not exists:
        op.add_column("oauth_clients", sa.Column("api_key_expires_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("oauth_clients", "api_key_expires_at")
