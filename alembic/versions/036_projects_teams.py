"""Project settings, archive state, viewer/owner roles and teams.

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

    op.create_table(
        "teams",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("invite_only", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.String(255), nullable=False),
        sa.UniqueConstraint("tenant_id", "name", name="uq_teams_tenant_name"),
    )
    op.create_index("ix_teams_tenant", "teams", ["tenant_id"])
    op.create_table(
        "team_memberships",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("team_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("role", sa.String(20), nullable=False, server_default=sa.text("'member'")),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("joined_by", sa.String(255), nullable=False),
        sa.UniqueConstraint("team_id", "user_id", name="uq_team_memberships_member"),
        sa.CheckConstraint("role in ('lead', 'member')", name="ck_team_memberships_role"),
    )
    op.create_index("ix_team_memberships_user", "team_memberships", ["user_id"])
    op.create_table(
        "team_projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("team_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.String(255),
                  sa.ForeignKey("projects.name", ondelete="CASCADE"), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("linked_by", sa.String(255), nullable=False),
        sa.UniqueConstraint("team_id", "project_id", name="uq_team_projects_link"),
    )
    op.create_index("ix_team_projects_project", "team_projects", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_team_projects_project", table_name="team_projects")
    op.drop_table("team_projects")
    op.drop_index("ix_team_memberships_user", table_name="team_memberships")
    op.drop_table("team_memberships")
    op.drop_index("ix_teams_tenant", table_name="teams")
    op.drop_table("teams")
    # Roles introduced by this revision have no earlier meaning: fold them back.
    op.execute("update project_memberships set role = 'admin' where role = 'owner'")
    # A viewer has no earlier read-only form; dropping it never widens access.
    op.execute("delete from project_memberships where role = 'viewer'")
    op.drop_constraint("ck_project_memberships_role", "project_memberships", type_="check")
    op.drop_constraint("ck_projects_memory_quota", "projects", type_="check")
    for column in ("updated_by", "updated_at", "archived_by", "archived_at", "memory_policy", "memory_quota"):
        op.drop_column("projects", column)
