"""Separate saved browser filters from retrieval checks.

Revision ID: 043_saved_query_surface
Revises: 042_retrieval_operations
"""

import sqlalchemy as sa

from alembic import op

revision = "043_saved_query_surface"
down_revision = "042_retrieval_operations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "saved_retrieval_queries",
        sa.Column("surface", sa.String(16), nullable=False, server_default="search"),
    )
    op.create_check_constraint(
        "ck_saved_retrieval_surface", "saved_retrieval_queries", "surface IN ('search', 'browse')"
    )


def downgrade() -> None:
    op.drop_constraint("ck_saved_retrieval_surface", "saved_retrieval_queries", type_="check")
    op.drop_column("saved_retrieval_queries", "surface")
