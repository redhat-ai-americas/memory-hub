"""SQLAlchemy ORM models for projects and project memberships.

Projects define enrollment policy (open vs invite-only). ProjectMembership
maps users to projects for scope-based access control. Project-scoped
memories are only visible to users who hold a membership in the memory's
project (stored in memory_nodes.scope_id).
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from memoryhub_core.models.base import Base

# Stored membership roles. "admin" and "member" keep their historical storage
# values and are presented as "project manager" and "contributor".
PROJECT_ROLES = ("owner", "admin", "member", "viewer")
PROJECT_ROLE_LABELS = {
    "owner": "Owner",
    "admin": "Project manager",
    "member": "Contributor",
    "viewer": "Viewer",
}
PROJECT_MANAGER_ROLES = frozenset({"owner", "admin"})
PROJECT_WRITER_ROLES = PROJECT_MANAGER_ROLES | {"member"}
AGENT_LOADING_POLICIES = ("eager", "on_demand", "off")


class Project(Base):
    """Project definition with enrollment policy."""

    __tablename__ = "projects"

    name: Mapped[str] = mapped_column(String(255), primary_key=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    invite_only: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )
    tenant_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        server_default=text("'default'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    # Maximum number of current, undeleted project memories; None is unlimited.
    memory_quota: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Declared defaults for agents and new memories, validated by the project service.
    memory_policy: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'"),
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)

    __table_args__ = (
        Index("ix_projects_tenant_id", "tenant_id"),
    )

    @property
    def archived(self) -> bool:
        return self.archived_at is not None

    def __repr__(self) -> str:
        return f"<Project name={self.name!r} invite_only={self.invite_only}>"


class ProjectMembership(Base):
    """Enrollment record linking a user to a project."""

    __tablename__ = "project_memberships"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("uuid_generate_v4()"),
    )
    project_id: Mapped[str] = mapped_column(
        String(255), ForeignKey("projects.name"), nullable=False,
    )
    user_id: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        server_default=text("'member'"),
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    joined_by: Mapped[str] = mapped_column(String(255), nullable=False)

    __table_args__ = (
        UniqueConstraint("project_id", "user_id", name="uq_project_memberships_member"),
        Index("ix_project_memberships_project", "project_id"),
        Index("ix_project_memberships_user", "user_id"),
    )

    def __repr__(self) -> str:
        return (
            f"<ProjectMembership id={self.id!s:.8} "
            f"project_id={self.project_id!r} user_id={self.user_id!r}>"
        )
