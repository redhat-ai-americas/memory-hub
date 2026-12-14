"""Memory lifecycle: undo a soft delete, and remove a memory for good.

Both changes run in the caller's transaction and never commit, so a review
decision can apply one and mark its request decided in a single commit
(``services.review_queue``). Each locks the memory's whole closure (its
versions in both directions and its descendants, ``queries.deletion``) before
changing it, and stages its own audit event: if the audit row cannot be
written, the change rolls back with the caller's transaction.

Policy. Rows outside the tenant are never read. When an ``Access`` is given,
the caller must moderate the memory's scope (``Access.moderates_scope``).
Personal memories are never removed or restored through review: a moderator
does not see them (#667).

Restore undoes exactly one soft delete. ``services.memory.stage_memory_delete``
stamps every live row of the closure with the same ``deleted_at``; restore
clears the rows carrying the root's stamp and leaves rows deleted earlier as
they are. Soft delete clears ``is_current``; restore makes the newest version
current again, and the restored descendants current as they were created.

Hard delete removes the whole closure. Relationships and contradiction
reports go with it (``ON DELETE CASCADE``); a request about the memory keeps
its row and history with ``memory_id`` cleared (``ON DELETE SET NULL``). The
audit event records a content hash, never the content.
"""

from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.exceptions import LifecycleConflictError, MemoryAccessDeniedError, MemoryNotFoundError
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.queries.memories import memory_by_id
from memoryhub_core.services.audit import stage_event
from memoryhub_core.services.memory import collect_delete_nodes


async def restore_deleted(
    session: AsyncSession,
    *,
    memory_id: uuid.UUID,
    tenant_id: str,
    actor_id: str,
    access: Access | None = None,
) -> dict:
    """Undo the soft delete of ``memory_id`` and of everything that delete removed with it."""
    root = await _locked_root(session, memory_id, tenant_id, access, action="restore")
    if root.deleted_at is None:
        raise LifecycleConflictError(f"Memory {memory_id} is not deleted")
    deleted_at = root.deleted_at  # the bulk update below synchronizes the loaded rows
    closure = await collect_delete_nodes(root, session, tenant_id, seed_locked=True)
    batch = {uid: node for uid, node in closure.items() if node.deleted_at == deleted_at}
    if any(node.storage_type == "s3" for node in batch.values()):
        # Soft delete removes external content after its commit; it cannot be brought back.
        raise LifecycleConflictError("The memory's external content was removed when it was deleted")
    versions = {uid for uid, node in batch.items() if node.parent_id is None}
    newer = {node.previous_version_id for node in closure.values() if node.previous_version_id is not None}
    heads = versions - newer
    if any(node.parent_id is None and node.deleted_at is None and node.is_current for node in closure.values()):
        raise LifecycleConflictError("A live version of this memory exists; restore it from there")
    await session.execute(update(MemoryNode).where(MemoryNode.tenant_id == tenant_id, MemoryNode.id.in_(batch))
                          .values(deleted_at=None, is_current=False))
    current = heads | (batch.keys() - versions)
    if current:
        await session.execute(update(MemoryNode).where(MemoryNode.tenant_id == tenant_id,
                                                       MemoryNode.id.in_(current)).values(is_current=True))
    await session.flush()
    stage_event(session, actor_id=actor_id, tenant_id=tenant_id, event_type="memory.restored", scope=root.scope,
                owner_id=root.owner_id, memory_id=root.id,
                metadata={"restored": len(batch), "deleted_at": deleted_at.isoformat()})
    return {"memory_id": str(root.id), "restored": len(batch)}


async def hard_delete(
    session: AsyncSession,
    *,
    memory_id: uuid.UUID,
    tenant_id: str,
    actor_id: str,
    reason: str,
    access: Access | None = None,
    allow_personal: bool = False,
    audit: bool = True,
) -> dict:
    """Remove ``memory_id`` with all its versions and descendants.

    ``allow_personal`` and ``audit=False`` are only for the operator's
    incident path (``services.admin.hard_delete_memory``), which writes its
    own audit records; review never removes a personal memory. Returns the
    external content references to remove after commit.
    """
    root = await _locked_root(session, memory_id, tenant_id, access, action="hard delete",
                              allow_personal=allow_personal)
    closure = await collect_delete_nodes(root, session, tenant_id, seed_locked=True)
    refs = sorted({n.content_ref for n in closure.values() if n.storage_type == "s3" and n.content_ref})
    content_hash = hashlib.sha256((root.content or "").encode("utf-8")).hexdigest()
    await session.execute(delete(MemoryNode).where(MemoryNode.tenant_id == tenant_id, MemoryNode.id.in_(closure)))
    await session.flush()
    versions = sum(1 for node in closure.values() if node.parent_id is None)
    if audit:
        stage_event(session, actor_id=actor_id, tenant_id=tenant_id, event_type="memory.hard_deleted",
                    scope=root.scope, owner_id=root.owner_id, memory_id=root.id,
                    metadata={"removed": len(closure), "versions": versions, "content_sha256": content_hash,
                              "reason": reason})
    return {"memory_id": str(root.id), "removed": len(closure), "versions": versions, "s3_refs": refs}


async def _locked_root(session, memory_id, tenant_id, access: Access | None, *, action: str,
                       allow_personal: bool = False) -> MemoryNode:
    root = (await session.execute(memory_by_id(memory_id, tenant_id, lock=True))).scalar_one_or_none()
    if root is None:
        raise MemoryNotFoundError(memory_id)
    if root.scope == "user" and not allow_personal:
        raise MemoryAccessDeniedError(f"Personal memories are not changed by a moderator ({action})")
    if access is not None and not access.moderates_scope(root.scope, root.scope_id, root.owner_id):
        raise MemoryAccessDeniedError(f"You do not moderate this memory's scope ({action})")
    return root
