"""Integration tests for PostgreSQL audit persistence.

Tests the dual-path audit architecture: events are written to both
PostgreSQL audit_log table AND JSON logs for backward compatibility.

Run locally with make test-integration; it uses the local Compose services by
default or externally managed services when configured. CI sets MEMORYHUB_DB_*
for its service containers.
"""

import uuid

import pytest
from sqlalchemy import select

from memoryhub_core.models.audit import AuditLog
from memoryhub_core.services.audit import record_event


@pytest.mark.integration
@pytest.mark.asyncio
async def test_audit_event_written_to_db(async_session):
    """Verify event is persisted to audit_log table."""
    test_memory_id = uuid.uuid4()

    await record_event(
        session=async_session,
        event_type="memory.write",
        actor_id="user-test",
        driver_id="user-test",
        scope="user",
        owner_id="user-test",
        memory_id=test_memory_id,
        decision="allowed",
        tenant_id="default",
        metadata={"test": True},
    )
    await async_session.commit()

    result = await async_session.execute(
        select(AuditLog).where(AuditLog.memory_id == test_memory_id)
    )
    event = result.scalar_one()

    assert event.event_type == "memory.write"
    assert event.actor_id == "user-test"
    assert event.driver_id == "user-test"
    assert event.scope == "user"
    assert event.owner_id == "user-test"
    assert event.memory_id == test_memory_id
    assert event.decision == "allowed"
    assert event.tenant_id == "default"
    assert event.event_metadata == {"test": True}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_audit_event_denied_operation(async_session):
    """Verify denied operations are audited."""
    await record_event(
        session=async_session,
        event_type="memory.read",
        actor_id="unauthorized-user",
        driver_id="unauthorized-user",
        scope="campaign",
        owner_id="owner-123",
        memory_id=None,
        decision="denied",
        tenant_id="default",
    )
    await async_session.commit()

    result = await async_session.execute(
        select(AuditLog).where(
            AuditLog.actor_id == "unauthorized-user",
            AuditLog.decision == "denied",
        )
    )
    event = result.scalar_one()

    assert event.event_type == "memory.read"
    assert event.decision == "denied"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_audit_event_fire_and_forget(async_session):
    """Verify audit failures don't propagate exceptions."""
    # The service layer catches and logs exceptions (fire-and-forget)
    # Invalid data that exceeds column constraints should not raise
    await record_event(
        session=async_session,
        event_type="x" * 100,  # Exceeds varchar(64) limit
        actor_id="user-test",
        driver_id="user-test",
        scope="user",
        owner_id="user-test",
        memory_id=None,
        decision="allowed",
        tenant_id="default",
    )
    # Should not raise — the service swallows the exception
    # Verify nothing was inserted (the transaction should still be valid)
    await async_session.rollback()  # Clear any pending transaction state
