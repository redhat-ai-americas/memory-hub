"""Per-person preferences and tenant defaults.

``memoryhub_user_preferences`` holds what a person saved: write defaults,
never-store choices, the memory-behavior profile, the Dreaming opt-out and
onboarding state. A person without a row gets the tenant defaults.
``notifications_seen_at`` marks the notification feed as read up to that
moment; the feed itself is read from ``audit_log`` (``queries.notifications``),
so no notification rows are stored.

``memoryhub_tenant_settings`` holds what a tenant's platform admins saved:
the organization profile, the defaults for people who saved nothing, and the
notification policy. The documents are validated by ``services.user_prefs``.
"""

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from memoryhub_core.models.base import Base


class UserPreference(Base):
    __tablename__ = "memoryhub_user_preferences"

    tenant_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    prefs: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Memory-behavior profile: revision of the saved profile and the last few before it.
    behavior_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    behavior_history: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    behavior_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notifications_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now(),
    )


class TenantSettings(Base):
    __tablename__ = "memoryhub_tenant_settings"

    tenant_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    values: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now(),
    )
