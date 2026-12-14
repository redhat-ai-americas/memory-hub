"""Review queue assignment for requests.

Revision ID: 037_review_queue
Revises: 036_projects_teams
"""

import sqlalchemy as sa

from alembic import op

revision = "037_review_queue"
down_revision = "036_projects_teams"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("review_requests", sa.Column("assigned_to", sa.String(255), nullable=True))
    op.add_column("review_requests", sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_review_requests_assignee", "review_requests", ["tenant_id", "assigned_to"],
        postgresql_where=sa.text("state = 'open'"),
    )


def downgrade() -> None:
    op.drop_index("ix_review_requests_assignee", table_name="review_requests")
    op.drop_column("review_requests", "assigned_at")
    op.drop_column("review_requests", "assigned_to")
