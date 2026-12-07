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
from memoryhub_core.exceptions import (
    LifecycleConflictError,
    MemoryAccessDeniedError,
    MemoryAlreadyDeletedError,
    MemoryNotFoundError,
)
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.schemas import MemoryNodeUpdate
from memoryhub_core.queries import memories as memory_queries
from memoryhub_core.queries import mutations as mutation_queries
from memoryhub_core.queries import projects as project_queries
from memoryhub_core.services.admin import quarantine_memory, restore_memory
from memoryhub_core.services.audit import stage_event
from memoryhub_core.services.embeddings import EmbeddingService
from memoryhub_core.services.memory import prepare_memory_delete, stage_memory_delete, update_memory
from memoryhub_core.services.memory import report_contradiction as _report_contradiction

QUARANTINE_ACTIONS = {"quarantine": "active", "restore": "quarantined"}
DEFAULT_REASON = "Dashboard moderation"


async def bulk_soft_delete(db: AsyncSession, access: Access, ids: list[uuid.UUID]) -> dict:
    """Delete each authorized closure and report item errors in one HTTP call.

    Each item uses a savepoint so a denied item cannot partially change its
    closure. Audit failures are not item errors: they abort the whole request
    and the caller rolls back every staged deletion.
    """
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate memory IDs")
    done = []
    errors = []
    s3_refs_to_delete = set()
    for memory_id in sorted(ids):
        try:
            async with db.begin_nested():
                plan = await prepare_memory_delete(
                    [memory_id], db, access.principal.tenant_id, can_delete=access.can_delete,
                )
                node = plan.roots[0]
                stage_event(
                    db, actor_id=access.principal.username, tenant_id=access.principal.tenant_id,
                    event_type="memory.delete", scope=node.scope, owner_id=node.owner_id,
                    memory_id=node.id, metadata={"deleted_rows": len(plan.nodes), "bulk": True},
                )
                refs = await stage_memory_delete(plan, db)
                await db.flush()
            s3_refs_to_delete.update(refs)
            done.append(str(memory_id))
        except MemoryNotFoundError:
            errors.append({"id": str(memory_id), "code": "not_found"})
        except MemoryAccessDeniedError:
            code = "not_found" if access.principal.role == "admin" else "forbidden"
            errors.append({"id": str(memory_id), "code": code})
        except (MemoryAlreadyDeletedError, mutation_queries.RelationshipBoundaryError):
            errors.append({"id": str(memory_id), "code": "conflict"})
    return {"done": done, "errors": errors, "s3_refs_to_delete": sorted(s3_refs_to_delete)}


async def bulk_set_weight(
    db: AsyncSession, access: Access, ids: list[uuid.UUID], weight: float,
    embedding: EmbeddingService,
) -> dict:
    """Version visible memories with one weight and one audited commit.

    Denied and stale items are reported individually. The successful items
    are staged in the caller's transaction; a write or audit failure aborts
    the transaction, so no unaudited version becomes visible.
    """
    if not 0 <= weight <= 1 or len(set(ids)) != len(ids):
        raise ValueError("Invalid bulk weight input")
    tenant = access.principal.tenant_id
    candidates = []
    errors = []
    for memory_id in sorted(ids):
        node = await memory_queries.get_memory_row(db, memory_id, tenant, lock=True)
        if node is None or not await project_queries.writable_by_human(db, access, node):
            errors.append({"id": str(memory_id), "code": "not_found"})
            continue
        if node.deleted_at is not None or node.status != "active" or not node.is_current:
            errors.append({"id": str(memory_id), "code": "conflict"})
            continue
        try:
            await mutation_queries.authorize_version_neighbors(db, access, node)
        except (mutation_queries.RelationshipBoundaryError, MemoryAccessDeniedError):
            errors.append({"id": str(memory_id), "code": "conflict"})
            continue
        candidates.append(node)

    done = []
    for node in candidates:
        if not node.is_current:
            errors.append({"id": str(node.id), "code": "conflict"})
            continue
        stage_event(db, actor_id=access.principal.username, tenant_id=tenant,
                    event_type="memory.update", scope=node.scope, owner_id=node.owner_id,
                    memory_id=node.id, metadata={"bulk": True, "weight": weight})
        version = await update_memory(
            node.id, MemoryNodeUpdate(weight=weight), db, embedding,
            actor_id=access.principal.username, driver_id=access.principal.username,
            commit=False,
        )
        done.append({"id": str(node.id), "version_id": str(version.id)})
    await db.flush()
    return {"done": done, "errors": errors}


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
