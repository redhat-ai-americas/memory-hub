"""Add trusted issuers and transition existing API keys to tenant policy.

Revision ID: 008_trusted_issuers
Revises: 007_api_key_expiry
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision: str = "008_trusted_issuers"
down_revision: str | None = "007_api_key_expiry"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE oauth_clients SET api_key_expires_at = now() + interval '90 days' "
               "WHERE api_key_hash IS NOT NULL AND api_key_expires_at IS NULL")
    op.execute("UPDATE api_keys SET expires_at = now() + interval '90 days' WHERE expires_at IS NULL")
    op.create_table(
        "trusted_issuers",
        sa.Column("id", UUID(as_uuid=False), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("issuer", sa.String(2048), nullable=False),
        sa.Column("audience", sa.String(255), nullable=False),
        sa.Column("jwks", sa.JSON(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "issuer", name="uq_trusted_issuers_tenant_issuer"),
    )
    op.create_index("ix_trusted_issuers_tenant_id", "trusted_issuers", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_trusted_issuers_tenant_id", table_name="trusted_issuers")
    op.drop_table("trusted_issuers")
