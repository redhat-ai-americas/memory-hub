"""SQLAlchemy ORM model for requests a person submits for someone else to decide.

A request asks for a change the requester may not make alone: promote a
memory to a wider scope, submit it as shared knowledge, join a project, or
restore a quarantined or deleted memory. Hard-delete requests are raised by
moderators and share the same lifecycle.

The request records the ask and its state. It never carries the change
itself: the decision is applied by the Core service that owns the mutation
(promotion, membership, moderation, lifecycle), in the same transaction that
marks the request decided. Contradiction reports are not requests; they keep
their own model and review path.

States: ``open`` until it is ``decided`` (with an ``outcome`` of
``approved`` or ``rejected``) or ``withdrawn`` by the requester. Both are
final.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from memoryhub_core.models.base import Base

REQUEST_KINDS = ("promotion", "shared_knowledge", "project_access", "restore", "hard_delete")
REQUEST_STATES = ("open", "decided", "withdrawn")
REQUEST_OUTCOMES = ("approved", "rejected")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ReviewRequest(Base):
    __tablename__ = "review_requests"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("uuid_generate_v4()"),
    )
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="open", server_default=text("'open'"))
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    requested_by: Mapped[str] = mapped_column(String(255), nullable=False)
    requested_via: Mapped[str] = mapped_column(
        String(32), nullable=False, default="dashboard", server_default=text("'dashboard'"),
    )
    # The memory the request is about. Kept when the memory is hard-deleted
    # (SET NULL), so the requester's history stays readable.
    memory_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("memory_nodes.id", ondelete="SET NULL"), nullable=True,
    )
    # Where the memory lived when the request was made: who may review it and
    # whether a narrowly scoped promotion preview is allowed (#667) are decided from these.
    memory_scope: Mapped[str | None] = mapped_column(String(50), nullable=True)
    memory_scope_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    memory_owner_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    target_scope: Mapped[str | None] = mapped_column(String(50), nullable=True)
    target_scope_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    project_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    project_role: Mapped[str | None] = mapped_column(String(50), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What makes two open requests the same ask (one open copy at a time).
    dedupe_key: Mapped[str] = mapped_column(String(512), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )
    decided_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The reviewer who took the request, while it is open (037_review_queue).
    assigned_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(_in("kind", REQUEST_KINDS), name="ck_review_requests_kind"),
        CheckConstraint(_in("state", REQUEST_STATES), name="ck_review_requests_state"),
        CheckConstraint(
            f"(state = 'decided' AND {_in('outcome', REQUEST_OUTCOMES)} AND decided_by IS NOT NULL "
            "AND decided_at IS NOT NULL) OR (state <> 'decided' AND outcome IS NULL)",
            name="ck_review_requests_decision",
        ),
        CheckConstraint(
            "(state = 'withdrawn') = (withdrawn_at IS NOT NULL)", name="ck_review_requests_withdrawn",
        ),
        Index(
            "uq_review_requests_open", "tenant_id", "requested_by", "kind", "dedupe_key",
            unique=True, postgresql_where=text("state = 'open'"),
        ),
        Index("ix_review_requests_requester", "tenant_id", "requested_by", "created_at"),
        Index("ix_review_requests_queue", "tenant_id", "state", "kind", "created_at"),
        Index("ix_review_requests_memory", "memory_id"),
        Index("ix_review_requests_assignee", "tenant_id", "assigned_to", postgresql_where=text("state = 'open'")),
    )

    def __repr__(self) -> str:
        return f"<ReviewRequest id={self.id!s:.8} kind={self.kind} state={self.state}>"
