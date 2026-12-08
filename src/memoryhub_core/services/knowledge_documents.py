"""Text document versions and provenance-backed memory extraction."""

import re
import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.knowledge import DocumentRevision, KnowledgeDocument
from memoryhub_core.models.schemas import MemoryNodeCreate
from memoryhub_core.queries import knowledge as knowledge_queries
from memoryhub_core.queries import projects as project_queries
from memoryhub_core.queries.memories import memory_rows
from memoryhub_core.services.audit import stage_event
from memoryhub_core.services.embeddings import EmbeddingService
from memoryhub_core.services.memory import create_memory

MAX_BODY = 2_000_000
TEXT_MIME = {"text/plain", "text/markdown", "text/x-markdown", "text/csv", "application/json", "text/html"}


def _validate_document(title: str, body: str, mime: str) -> None:
    if not title.strip() or len(title) > 255:
        raise ValueError("Document title is required and must fit in 255 characters")
    if not body.strip() or len(body.encode("utf-8")) > MAX_BODY:
        raise ValueError("Document text is required and must fit in 2 MB")
    if mime not in TEXT_MIME:
        raise ValueError("Only text, Markdown, CSV, JSON and HTML documents are supported")


def passages(body: str) -> list[dict]:
    """Stable line offsets, used for extraction and source citations."""
    return [
        {"i": index, "start": match.start(), "end": match.end(), "text": match.group()}
        for index, match in enumerate(re.finditer(r"[^\n\r]+", body)) if match.group().strip()
    ]


def _row(doc: KnowledgeDocument, access: Access, memories: int = 0, changed: int = 0) -> dict:
    return {
        "id": str(doc.id), "owner": access.visible_identity(doc.owner_id),
        "title": doc.title, "mime": doc.mime, "size": len(doc.body.encode("utf-8")),
        "version": doc.version, "project": doc.project_id,
        "created_at": doc.created_at, "updated_at": doc.updated_at,
        "memories": memories, "changed": changed,
        "mine": doc.owner_id == access.principal.username,
    }


async def list_documents(db: AsyncSession, access: Access) -> list[dict]:
    result = []
    for doc in await knowledge_queries.documents(db, access):
        links = await knowledge_queries.document_memories(db, access, doc.id)
        changed = sum(_link_status(doc.body, node) != "ok" for node in links)
        result.append(_row(doc, access, len(links), changed))
    return result


async def create_document(db: AsyncSession, access: Access, *, title: str, body: str,
                          mime: str = "text/plain", project: str | None = None) -> KnowledgeDocument:
    if access.principal.role != "user":
        raise PermissionError("Documents are available to people only")
    _validate_document(title, body, mime)
    if project and not await project_queries.writable_human_project(db, access, project):
        raise PermissionError("Project write access is required")
    doc = KnowledgeDocument(
        id=uuid.uuid4(), tenant_id=access.principal.tenant_id,
        owner_id=access.principal.username, project_id=project,
        title=title.strip(), body=body, mime=mime, version=1,
    )
    db.add(doc)
    await db.flush()
    db.add(DocumentRevision(document_id=doc.id, version=1, title=doc.title, body=body))
    stage_event(db, actor_id=access.principal.username, tenant_id=doc.tenant_id,
                event_type="knowledge.document_created", scope="project" if project else "user",
                owner_id=doc.owner_id, metadata={"document_id": str(doc.id)})
    await db.commit()
    await db.refresh(doc)
    return doc


async def update_document(db: AsyncSession, access: Access, document_id: uuid.UUID, *,
                          title: str | None = None, body: str | None = None) -> dict:
    doc = await knowledge_queries.document(db, access, document_id, lock=True)
    if doc is None:
        raise LookupError("Document not found")
    if doc.owner_id != access.principal.username:
        raise PermissionError("Only the document owner may change it")
    if doc.project_id and not await project_queries.writable_human_project(db, access, doc.project_id):
        raise PermissionError("Project write access is required")
    next_title = title if title is not None else doc.title
    next_body = body if body is not None else doc.body
    _validate_document(next_title, next_body, doc.mime)
    if next_title == doc.title and next_body == doc.body:
        return {"reprocessed": None}
    doc.title, doc.body, doc.version = next_title.strip(), next_body, doc.version + 1
    doc.updated_at = datetime.now(UTC)
    db.add(DocumentRevision(document_id=doc.id, version=doc.version, title=doc.title, body=doc.body))
    links = await knowledge_queries.document_memories(db, access, doc.id)
    counts = {"ok": 0, "moved": 0, "changed": 0}
    for node in links:
        counts[_link_status(doc.body, node)] += 1
    stage_event(db, actor_id=access.principal.username, tenant_id=doc.tenant_id,
                event_type="knowledge.document_updated", scope="project" if doc.project_id else "user",
                owner_id=doc.owner_id, metadata={"document_id": str(doc.id), "version": doc.version})
    await db.commit()
    return {"reprocessed": counts}


async def delete_document(db: AsyncSession, access: Access, document_id: uuid.UUID) -> None:
    doc = await knowledge_queries.document(db, access, document_id, lock=True)
    if doc is None:
        raise LookupError("Document not found")
    if doc.owner_id != access.principal.username:
        raise PermissionError("Only the document owner may delete it")
    if doc.project_id and not await project_queries.writable_human_project(db, access, doc.project_id):
        raise PermissionError("Project write access is required")
    doc.deleted_at = datetime.now(UTC)
    stage_event(db, actor_id=access.principal.username, tenant_id=doc.tenant_id,
                event_type="knowledge.document_deleted", scope="project" if doc.project_id else "user",
                owner_id=doc.owner_id, metadata={"document_id": str(doc.id)})
    await db.commit()


def _link_status(body: str, node) -> str:
    metadata = node.metadata_ or {}
    start, end = metadata.get("document_start"), metadata.get("document_end")
    excerpt = metadata.get("document_excerpt", node.content)
    if isinstance(start, int) and isinstance(end, int) and body[start:end] == excerpt:
        return "ok"
    return "moved" if excerpt in body else "changed"


async def get_document(db: AsyncSession, access: Access, document_id: uuid.UUID) -> dict:
    doc = await knowledge_queries.document(db, access, document_id)
    if doc is None:
        raise LookupError("Document not found")
    nodes = await knowledge_queries.document_memories(db, access, document_id)
    links = [
        {"memory_id": str(node.id), "start": (node.metadata_ or {}).get("document_start", 0),
         "end": (node.metadata_ or {}).get("document_end", 0), "status": _link_status(doc.body, node),
         "doc_version": (node.metadata_ or {}).get("document_version", 1),
         "stub": node.stub, "scope": node.scope, "is_current": node.is_current}
        for node in nodes
    ]
    return {**_row(doc, access, len(nodes), sum(link["status"] != "ok" for link in links)),
            "body": doc.body, "passages": [
                {**p, "memories": [link["memory_id"] for link in links
                                   if p["start"] <= link["start"] < p["end"]]}
                for p in passages(doc.body)
            ], "links": links}


async def extract_memories(db: AsyncSession, access: Access, document_id: uuid.UUID, *,
                           spans: list[dict], scope: str, scope_id: str | None,
                           weight: float, domains: list[str] | None, version: int | None = None,
                           embedding: EmbeddingService) -> dict:
    doc = await knowledge_queries.document(db, access, document_id, lock=True)
    if doc is None:
        raise LookupError("Document not found")
    if doc.owner_id != access.principal.username:
        raise PermissionError("Only the document owner may extract memories")
    if version is not None and version != doc.version:
        raise ValueError("The document changed; reload before extracting memories")
    if (doc.project_id is None and (scope != "user" or scope_id is not None)) or (
        doc.project_id is not None and (scope != "project" or scope_id != doc.project_id)
    ):
        raise ValueError("Memory scope must match the document scope")
    if doc.project_id and not await project_queries.writable_human_project(db, access, doc.project_id):
        raise PermissionError("Project write access is required")
    if not 0 <= weight <= 1:
        raise ValueError("Weight must be between zero and one")
    if len(spans) > 50:
        raise ValueError("At most 50 passages can be extracted at once")
    tenant, owner, expected_version, body = doc.tenant_id, doc.owner_id, doc.version, doc.body
    created, failed = [], []
    for span in spans:
        current = await knowledge_queries.document(db, access, document_id, lock=True)
        if current is None or current.version != expected_version:
            raise ValueError("The document changed during extraction")
        start, end = span.get("start"), span.get("end")
        if not isinstance(start, int) or not isinstance(end, int) or not (0 <= start < end <= len(body)):
            failed.append({"start": start or 0, "detail": "Invalid passage range"})
            continue
        excerpt = body[start:end]
        content = span.get("content") if span.get("content") is not None else excerpt
        if not isinstance(content, str) or not content.strip():
            failed.append({"start": start, "detail": "Empty passage"})
            continue

        def audit_write(session, node):
            stage_event(session, actor_id=owner, tenant_id=tenant,
                        event_type="knowledge.memory_extracted", scope=scope,
                        owner_id=owner, memory_id=node.id,
                        metadata={"document_id": str(document_id), "version": expected_version})
            stage_event(session, actor_id=owner, tenant_id=tenant,
                        event_type="memory.write", scope=scope, owner_id=owner,
                        memory_id=node.id, metadata={"source": "import"})

        try:
            memory, result = await create_memory(
                MemoryNodeCreate(
                    content=content, scope=scope, scope_id=scope_id,
                    owner_id=owner, actor_id=owner, driver_id=owner, weight=weight,
                    source="import", content_type="knowledge", domains=domains,
                    metadata={"document_id": str(document_id), "document_version": expected_version,
                              "document_start": start, "document_end": end,
                              "document_excerpt": excerpt},
                ), db, embedding, tenant_id=tenant, before_commit=audit_write, commit_seed=False,
            )
            if memory is None:
                await db.rollback()
                failed.append({"start": start, "detail": result.get("reason") or "Curation blocked the passage"})
            else:
                created.append(str(memory.id))
        except Exception:
            await db.rollback()
            raise
    return {"created": created, "failed": failed}


async def memory_source(db: AsyncSession, access: Access, memory_id: uuid.UUID) -> dict:
    rows = await memory_rows(db, [memory_id], access.principal.tenant_id, access=access, content=True)
    if not rows:
        raise LookupError("Memory not found")
    node = rows[0]
    metadata = node.metadata_ or {}
    value = metadata.get("document_id")
    if not value:
        return {"linked": False}
    try:
        document_id = uuid.UUID(value)
    except (ValueError, TypeError):
        return {"linked": False}
    doc = await knowledge_queries.document(db, access, document_id)
    if doc is None:
        return {"linked": True, "redacted": True}
    return {
        "linked": True, "document_id": str(doc.id), "title": doc.title,
        "status": _link_status(doc.body, node), "version": metadata.get("document_version", 1),
        "start": metadata.get("document_start"), "end": metadata.get("document_end"),
    }
