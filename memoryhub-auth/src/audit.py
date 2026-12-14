"""Stage auth-owned audit events in the same transaction as the mutation."""

from sqlalchemy.ext.asyncio import AsyncSession

from src.models import AuthAuditEvent


def stage_issuer_event(session: AsyncSession, *, actor_id: str, tenant_id: str,
                       event_type: str, issuer: str) -> None:
    session.add(AuthAuditEvent(event_type=event_type, actor_id=actor_id, driver_id=actor_id,
                               owner_id=actor_id, tenant_id=tenant_id, scope="tenant",
                               decision="allowed", event_metadata={"issuer": issuer}))
