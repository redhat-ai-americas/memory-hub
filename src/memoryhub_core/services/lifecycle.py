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
they are. Soft delete clears ``is_current`` but retains external content.
Restore selects the newest root version and reconstructs current branches
beneath that root, leaving historical branches non-current.

Hard delete removes the whole closure. Relationships and contradiction
reports go with it (``ON DELETE CASCADE``); a request about the memory keeps
its row and history with ``memory_id`` cleared (``ON DELETE SET NULL``). The
audit event records a content hash, never the content.
"""

from __future__ import annotations

import hashlib
import uuid
from functools import lru_cache

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.config import MinIOSettings
from memoryhub_core.exceptions import LifecycleConflictError, MemoryAccessDeniedError, MemoryNotFoundError
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.reconciliation import ReconciliationDecision
from memoryhub_core.queries.memories import memory_by_id
from memoryhub_core.services.audit import stage_event
from memoryhub_core.services.memory import collect_delete_nodes
from memoryhub_core.storage.s3 import S3StorageAdapter


@lru_cache(maxsize=1)
def get_s3_storage_adapter() -> S3StorageAdapter:
    """Return the shared adapter used by both HTTP and operator hard deletes."""
    return S3StorageAdapter(MinIOSettings())


async def delete_s3_contents(content_refs: list[str]) -> None:
    """Delete external objects after their database rows have committed."""
    if content_refs:
        await get_s3_storage_adapter().delete_contents(content_refs)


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
    versions = {uid for uid, node in batch.items() if node.logical_id == root.logical_id}
    newer = {node.previous_version_id for node in batch.values()
             if node.logical_id == root.logical_id and node.previous_version_id is not None}
    heads = versions - newer
    if not heads and versions:
        heads = {max((batch[uid] for uid in versions),
                     key=lambda node: (node.version, node.updated_at, str(node.id))).id}
    if any(node.logical_id == root.logical_id and node.deleted_at is None and node.is_current
           for node in closure.values()):
        raise LifecycleConflictError("A live version of this memory exists; restore it from there")
    # The bulk update below can expire ORM attributes on the loaded rows. Pick
    # the current root and branch heads while all values are still available.
    current = _current_restored_nodes(batch, heads)
    await session.execute(update(MemoryNode).where(MemoryNode.tenant_id == tenant_id, MemoryNode.id.in_(batch))
                          .values(deleted_at=None, is_current=False))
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
    closure = await collect_delete_nodes(
        root, session, tenant_id, seed_locked=True, include_logical_copies=True,
    )
    refs = {n.content_ref for n in closure.values() if n.storage_type == "s3" and n.content_ref}
    content_hash = await _content_hash(root)
    await session.execute(delete(ReconciliationDecision).where(
        ReconciliationDecision.tenant_id == tenant_id,
        or_(ReconciliationDecision.memory_id.in_(closure),
            ReconciliationDecision.nearest_match_id.in_(closure)),
    ))
    await session.execute(delete(MemoryNode).where(MemoryNode.tenant_id == tenant_id, MemoryNode.id.in_(closure)))
    await session.flush()
    if refs:
        remaining_refs = set((await session.execute(
            select(MemoryNode.content_ref).where(MemoryNode.content_ref.in_(refs))
        )).scalars())
        refs.difference_update(remaining_refs)
    versions = sum(1 for node in closure.values() if node.parent_id is None)
    if audit:
        stage_event(session, actor_id=actor_id, tenant_id=tenant_id, event_type="memory.hard_deleted",
                    scope=root.scope, owner_id=root.owner_id, memory_id=root.id,
                    metadata={"removed": len(closure), "versions": versions, "content_sha256": content_hash,
                              "reason": reason})
    return {"memory_id": str(root.id), "removed": len(closure), "versions": versions,
            "s3_refs": sorted(refs), "content_sha256": content_hash}


def _current_restored_nodes(batch: dict[uuid.UUID, MemoryNode], root_heads: set[uuid.UUID]) -> set[uuid.UUID]:
    """Select the latest root and branch lineage beneath each current parent."""
    current = set(root_heads)
    pending = list(root_heads)
    while pending:
        parent_id = pending.pop()
        by_logical_id: dict[uuid.UUID, list[MemoryNode]] = {}
        for node in batch.values():
            if node.parent_id == parent_id:
                by_logical_id.setdefault(node.logical_id, []).append(node)
        for candidates in by_logical_id.values():
            candidate_ids = {node.id for node in candidates}
            superseded = {node.previous_version_id for node in candidates
                          if node.previous_version_id in candidate_ids}
            heads = [node for node in candidates if node.id not in superseded]
            if not heads:
                heads = candidates
            selected = max(heads, key=lambda node: (node.version, node.updated_at, str(node.id)))
            if selected.id not in current:
                current.add(selected.id)
                pending.append(selected.id)
    return current


async def _content_hash(node: MemoryNode) -> str:
    """Hash full S3 content; database rows contain only a display prefix."""
    if node.storage_type == "s3":
        if not node.content_ref:
            raise LifecycleConflictError("The memory's external content reference is missing")
        content = await get_s3_storage_adapter().get_content(node.content_ref)
    else:
        content = node.content or ""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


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
