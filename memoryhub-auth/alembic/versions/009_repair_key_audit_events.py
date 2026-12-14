"""Restore the API-key audit table if its recorded revision outran its schema.

Revision ID: 009_repair_key_audit_events
Revises: 008_trusted_issuers
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision: str = "009_repair_key_audit_events"
down_revision: str | None = "008_trusted_issuers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("key_audit_events"):
        op.create_table(
            "key_audit_events",
            sa.Column("id", UUID(as_uuid=False), primary_key=True),
            sa.Column("tenant_id", sa.String(255), nullable=False),
            sa.Column("client_id", sa.String(255), nullable=False),
            sa.Column("key_id", sa.String(255), nullable=False),
            sa.Column("event_type", sa.String(64), nullable=False),
            sa.Column("actor_id", sa.String(255), nullable=False),
            sa.Column("prefix", sa.String(16), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )

    indexes = {index["name"] for index in sa.inspect(bind).get_indexes("key_audit_events")}
    if "ix_key_audit_events_tenant_id" not in indexes:
        op.create_index("ix_key_audit_events_tenant_id", "key_audit_events", ["tenant_id"])


def downgrade() -> None:
    # This repair may have adopted a table that predated the revision. Keep
    # audit records intact when the revision is rolled back.
    pass
