"""Audit service for persistent event logging.

Replaces the stub implementation (logger-only) with PostgreSQL persistence.
Audit events are written to the audit_log table with RLS-enforced immutability.

Every MCP tool invocation that touches authorization or data mutation calls
record_event() to emit an audit event. The service is fire-and-forget: audit
failures are logged but never propagate to the caller, ensuring that audit
infrastructure issues never block memory operations.
"""

import logging
import uuid

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.audit_events import SERVED_EVENT
from memoryhub_core.models.memory import MemoryNode

logger = logging.getLogger(__name__)


async def record_event(
    session: AsyncSession,
    event_type: str,
    actor_id: str,
    driver_id: str,
    scope: str,
    owner_id: str,
    memory_id: uuid.UUID | str | None,
    decision: str,
    tenant_id: str,
    metadata: dict | None = None,
) -> None:
    """Insert an audit event into the audit_log table.

    Fire-and-forget: exceptions are logged but never propagate to caller.
    The audit event participates in the caller's transaction — if the
    caller's transaction rolls back, the audit event rolls back too.

    Denied events are committed on their own, in a separate session on the
    same engine: the tool raises right after a denial and its transaction is
    rolled back, which would otherwise drop the event. Allowed events commit
    with the operation they describe.

    Args:
        session: SQLAlchemy async session (shared with the operation being audited)
        event_type: Dot-separated event kind (e.g., "memory.write")
        actor_id: Authenticated principal performing the operation
        driver_id: Upstream human/system on whose behalf the action was taken
        scope: Memory scope (user, project, campaign, ...) or "session"
        owner_id: Owner of the target memory or resource
        memory_id: UUID of the target memory, or None for non-memory ops
        decision: "allowed" or "denied"
        tenant_id: Tenant this event belongs to
        metadata: Optional dict with additional context (query terms, etc.)

    Example:
        await record_event(
            session=session,
            event_type="memory.write",
            actor_id="user-alice",
            driver_id="human-bob",
            scope="project",
            owner_id="project-1",
            memory_id=None,
            decision="allowed",
            tenant_id="default",
            metadata={"project_id": "project-1"},
        )
    """
    try:
        # Normalize memory_id to UUID if it's a string
        if isinstance(memory_id, str):
            memory_id = uuid.UUID(memory_id)

        stmt = insert(AuditLog).values(
            event_type=event_type,
            actor_id=actor_id,
            driver_id=driver_id,
            scope=scope,
            owner_id=owner_id,
            memory_id=memory_id,
            decision=decision,
            event_metadata=metadata,
            tenant_id=tenant_id,
        )
        if decision == "denied" and isinstance(session.bind, AsyncEngine):
            async with AsyncSession(session.bind) as own:
                await own.execute(stmt)
                await own.commit()
            return
        # A failed optional insert must not poison the caller's PostgreSQL
        # transaction. The savepoint rolls back only this audit attempt.
        async with session.begin_nested():
            await session.execute(stmt)
        # NOTE: We do not commit here — the caller manages the transaction.
        # This ensures the audit event participates in the same transaction
        # as the operation being audited. If the operation rolls back, the
        # audit event rolls back too (which is correct — we don't want to
        # record "allowed" if the write ultimately failed).

    except Exception as exc:
        # Fire-and-forget: log the failure but never propagate to caller
        logger.error(
            "Audit insert failed for event_type=%s actor_id=%s: %s",
            event_type,
            actor_id,
            exc,
            exc_info=True,
        )
        # Swallow the exception — audit failures never block operations


def stage_event(session, *, actor_id: str, tenant_id: str, event_type: str,
                scope: str, owner_id: str, memory_id=None, metadata=None):
    """Stage an allowed human event atomically with a pending mutation.

    Unlike the best-effort async recorder, this does not catch persistence
    errors: failure of a required human audit also rolls back the mutation.
    """
    session.add(AuditLog(
        event_type=event_type, actor_id=actor_id, driver_id=actor_id,
        scope=scope, owner_id=owner_id, memory_id=memory_id, decision="allowed",
        event_metadata=metadata, tenant_id=tenant_id,
    ))


async def record_served(session: AsyncSession, *, actor_id: str, driver_id: str, tenant_id: str,
                        served: list[tuple[uuid.UUID | str, str]], query_id: str | None = None) -> None:
    """One ``memory.served`` event per memory an agent was given by search.

    ``served`` is ``(memory_id, delivery)`` in rank order, delivery "full" or
    "stub". The usage read model (``queries.audit``) compares these with the
    agent's later reads to tell which memories it used. Participates in the
    caller's transaction; a failure is logged and never blocks the search.
    """
    if not served:
        return
    try:
        async with session.begin_nested():
            ids = [uuid.UUID(str(memory_id)) for memory_id, _ in served]
            owners = {row.id: row for row in (await session.execute(
                select(MemoryNode.id, MemoryNode.scope, MemoryNode.owner_id)
                .where(MemoryNode.id.in_(ids), MemoryNode.tenant_id == tenant_id)
            )).all()}
            rows = [
                {"event_type": SERVED_EVENT, "actor_id": actor_id, "driver_id": driver_id,
                 "scope": owners[memory_id].scope, "owner_id": owners[memory_id].owner_id,
                 "memory_id": memory_id, "decision": "allowed", "tenant_id": tenant_id,
                 "event_metadata": {"delivery": delivery, "rank": rank, "query_id": query_id}}
                for rank, (memory_id, (_, delivery)) in enumerate(zip(ids, served, strict=True), start=1)
                if memory_id in owners
            ]
            if rows:
                await session.execute(insert(AuditLog), rows)
    except Exception as exc:  # noqa: BLE001 - audit never blocks a search
        logger.error("memory.served audit failed for actor_id=%s: %s", actor_id, exc, exc_info=True)
