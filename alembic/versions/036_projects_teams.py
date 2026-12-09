"""Project settings, archive state, viewer and owner roles.

Existing memberships keep their stored roles: "admin" is presented as project
manager and "member" as contributor. "owner" and "viewer" are new values.

Revision ID: 036_projects_teams
Revises: 034_requests
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "036_projects_teams"
down_revision = "034_requests"
branch_labels = None
depends_on = None

_ROLES = "role in ('owner', 'admin', 'member', 'viewer')"


def upgrade() -> None:
    op.add_column("projects", sa.Column("memory_quota", sa.Integer(), nullable=True))
    op.add_column("projects", sa.Column(
        "memory_policy", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb"),
    ))
    op.add_column("projects", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("projects", sa.Column("archived_by", sa.String(255), nullable=True))
    op.add_column("projects", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("projects", sa.Column("updated_by", sa.String(255), nullable=True))
    op.create_check_constraint("ck_projects_memory_quota", "projects", "memory_quota is null or memory_quota > 0")
    # Role was free text; anything unrecognized gets the least privileged write role.
    op.execute(f"update project_memberships set role = 'member' where not ({_ROLES})")
    op.create_check_constraint("ck_project_memberships_role", "project_memberships", _ROLES)


def downgrade() -> None:
    # Roles introduced by this revision have no earlier meaning: fold them back.
    op.execute("update project_memberships set role = 'admin' where role = 'owner'")
    # A viewer has no earlier read-only form; dropping it never widens access.
    op.execute("delete from project_memberships where role = 'viewer'")
    op.drop_constraint("ck_project_memberships_role", "project_memberships", type_="check")
    op.drop_constraint("ck_projects_memory_quota", "projects", type_="check")
    for column in ("updated_by", "updated_at", "archived_by", "archived_at", "memory_policy", "memory_quota"):
        op.drop_column("projects", column)
