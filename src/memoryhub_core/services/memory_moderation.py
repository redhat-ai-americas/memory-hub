"""Human moderation of memories: quarantine, release and contradiction reports.

The dashboard calls these instead of repeating the checks in a page adapter.
Each function authorizes every memory under lock before changing any, stages
its audit rows in the caller's transaction, so an audit failure rolls the
change back. Both ``set_quarantine`` and ``report_contradiction`` leave the
commit to the caller; the shared Core report service used by MCP flushes the
report and audit rows in that transaction. Restore from deletion and hard delete go through a review request
(``services.requests`` and ``services.review_queue``), which applies
``services.lifecycle``.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.exceptions import LifecycleConflictError, MemoryAccessDeniedError, MemoryNotFoundError
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.queries import memories as memory_queries
from memoryhub_core.queries import projects as project_queries
from memoryhub_core.services.admin import quarantine_memory, restore_memory
from memoryhub_core.services.audit import stage_event
from memoryhub_core.services.memory import report_contradiction as _report_contradiction

QUARANTINE_ACTIONS = {"quarantine": "active", "restore": "quarantined"}
DEFAULT_REASON = "Dashboard moderation"


async def set_quarantine(
    db: AsyncSession, access: Access, ids: list[uuid.UUID], *, action: str, reason: str | None = None
) -> list[MemoryNode]:
    """Quarantine active memories, or release (``restore``) quarantined ones.

    All or nothing: every memory is locked and checked first. Raises
    ``MemoryAccessDeniedError`` for a person, ``MemoryNotFoundError`` for a
    memory the Admin does not moderate (it is not revealed) and
    ``LifecycleConflictError`` when a memory is not in the expected state.
    After the caller commits, ``services.admin.record_moderation_audit``
    reports the change to the operator log.
    """
    if action not in QUARANTINE_ACTIONS:
        raise ValueError(f"Unsupported moderation action '{action}'")
    if access.principal.role != "admin":
        raise MemoryAccessDeniedError("Moderation is for moderators")
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate memory IDs")
    tenant = access.principal.tenant_id
    nodes = []
    for memory_id in sorted(ids):
        node = await memory_queries.get_memory_row(db, memory_id, tenant, lock=True)
        if node is None or not access.can_moderate(node):
            raise MemoryNotFoundError(memory_id)
        if node.scope == "project" and not await project_queries.human_membership(
            db, access, node.scope_id, admin=True
        ):
            raise MemoryNotFoundError(memory_id)
        if node.status != QUARANTINE_ACTIONS[action]:
            raise LifecycleConflictError("Memory status does not permit this transition")
        nodes.append(node)
    reason = reason.strip() if reason and reason.strip() else DEFAULT_REASON
    service = quarantine_memory if action == "quarantine" else restore_memory
    for node in nodes:
        stage_event(
            db, actor_id=access.principal.username, tenant_id=tenant, event_type=f"admin.{action}",
            scope=node.scope, owner_id=node.owner_id, memory_id=node.id, metadata={"reason": reason},
        )
        await service(
            db, memory_id=node.id, tenant_id=tenant, actor_id=access.principal.username,
            actor_type="user", reason=reason, commit=False,
        )
    return nodes


async def report_contradiction(
    db: AsyncSession, access: Access, memory_id: uuid.UUID, *, observed_behavior: str, confidence: float
) -> int:
    """Record what was observed against a memory the person may change.

    The report and its audit row are staged in the caller's transaction, which
    must commit before acknowledging success. Returns the number of unresolved
    reports on the memory. Raises
    ``MemoryNotFoundError`` for a memory the person may not change.
    """
    node = await memory_queries.get_memory_row(db, memory_id, access.principal.tenant_id, lock=True)
    if node is None or not await project_queries.writable_by_human(db, access, node):
        raise MemoryNotFoundError(memory_id)
    stage_event(
        db, actor_id=access.principal.username, tenant_id=access.principal.tenant_id,
        event_type="memory.contradiction_reported", scope=node.scope, owner_id=node.owner_id, memory_id=node.id,
    )
    return await _report_contradiction(memory_id, observed_behavior, confidence, access.principal.username, db)
