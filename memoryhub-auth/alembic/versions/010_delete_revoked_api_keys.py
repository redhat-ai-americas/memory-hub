"""Remove revoked API-key hashes while keeping security audit history.

Revision ID: 010_delete_revoked_api_keys
Revises: 009_repair_key_audit_events
"""

from collections.abc import Sequence

from alembic import op

revision: str = "010_delete_revoked_api_keys"
down_revision: str | None = "009_repair_key_audit_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Preserve a revocation event for legacy rows if one was not recorded.
    op.execute(
        """
        INSERT INTO key_audit_events
            (id, tenant_id, client_id, key_id, event_type, actor_id, prefix, created_at)
        SELECT uuid_generate_v4(), revoked_key.tenant_id, revoked_key.client_id, revoked_key.id::text,
               'identity.key_revoked', COALESCE(revoked_key.revoked_by, 'system:migration'),
               revoked_key.prefix, COALESCE(revoked_key.revoked_at, now())
        FROM api_keys AS revoked_key
        WHERE revoked_key.revoked_at IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM key_audit_events AS event
              WHERE event.key_id = revoked_key.id::text
                AND event.event_type = 'identity.key_revoked'
          )
        """
    )
    op.execute("DELETE FROM api_keys WHERE revoked_at IS NOT NULL")


def downgrade() -> None:
    # Deleted key hashes cannot be restored. The audit events remain intact.
    pass
