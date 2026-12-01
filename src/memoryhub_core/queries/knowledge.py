"""Shared, visibility-first reads for documents, packs and living pages."""

import uuid

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.contradiction import ContradictionReport
from memoryhub_core.models.knowledge import ContextPack, KnowledgeDocument
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.project import Project, ProjectMembership


def _user(access: Access) -> str:
    if access.principal.role != "user":
        raise PermissionError("Knowledge is available to people only")
    return access.principal.username


async def writable_project(db: AsyncSession, access: Access, project_id: str) -> bool:
    _user(access)
    if project_id not in access.human_projects:
        return False
    stmt = select(ProjectMembership.role).join(Project, Project.name == ProjectMembership.project_id).where(
        Project.tenant_id == access.principal.tenant_id,
        ProjectMembership.project_id == project_id,
        ProjectMembership.user_id == access.principal.username,
    ).with_for_update(of=Project)
    return (await db.execute(stmt)).scalar_one_or_none() in {"owner", "admin", "member"}


async def documents(db: AsyncSession, access: Access):
    owner = _user(access)
    stmt = (
        select(KnowledgeDocument)
        .where(KnowledgeDocument.tenant_id == access.principal.tenant_id,
               KnowledgeDocument.deleted_at.is_(None),
               or_(and_(KnowledgeDocument.project_id.is_(None), KnowledgeDocument.owner_id == owner),
                   KnowledgeDocument.project_id.in_(access.human_projects)))
        .order_by(KnowledgeDocument.updated_at.desc(), KnowledgeDocument.id)
    )
    return (await db.execute(stmt)).scalars().all()


async def document(db: AsyncSession, access: Access, document_id: uuid.UUID, *, lock=False):
    owner = _user(access)
    stmt = select(KnowledgeDocument).where(
        KnowledgeDocument.id == document_id,
        KnowledgeDocument.tenant_id == access.principal.tenant_id,
        KnowledgeDocument.deleted_at.is_(None),
        or_(and_(KnowledgeDocument.project_id.is_(None), KnowledgeDocument.owner_id == owner),
            KnowledgeDocument.project_id.in_(access.human_projects)),
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def document_memories(db: AsyncSession, access: Access, document_id: uuid.UUID):
    _user(access)
    stmt = select(MemoryNode).where(
        access.clause(MemoryNode), MemoryNode.is_current.is_(True),
        MemoryNode.deleted_at.is_(None), MemoryNode.parent_id.is_(None),
        MemoryNode.metadata_["document_id"].astext == str(document_id),
    ).order_by(MemoryNode.created_at, MemoryNode.id)
    return (await db.execute(stmt)).scalars().all()


async def packs(db: AsyncSession, access: Access):
    owner = _user(access)
    stmt = select(ContextPack).where(
        ContextPack.tenant_id == access.principal.tenant_id,
        or_(and_(ContextPack.visibility == "private", ContextPack.owner_id == owner),
            and_(ContextPack.visibility == "project", ContextPack.project_id.in_(access.human_projects))),
    ).order_by(ContextPack.updated_at.desc(), ContextPack.id)
    return (await db.execute(stmt)).scalars().all()


async def pack(db: AsyncSession, access: Access, pack_id: uuid.UUID, *, lock=False):
    owner = _user(access)
    stmt = select(ContextPack).where(
        ContextPack.id == pack_id, ContextPack.tenant_id == access.principal.tenant_id,
        or_(and_(ContextPack.visibility == "private", ContextPack.owner_id == owner),
            and_(ContextPack.visibility == "project", ContextPack.project_id.in_(access.human_projects))),
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def visible_memories(db: AsyncSession, access: Access, ids: list[uuid.UUID]):
    _user(access)
    if not ids:
        return []
    stmt = select(MemoryNode).where(
        access.clause(MemoryNode), MemoryNode.id.in_(ids),
        MemoryNode.is_current.is_(True), MemoryNode.deleted_at.is_(None),
    )
    return (await db.execute(stmt)).scalars().all()


async def page_memories(db: AsyncSession, access: Access, *, kind: str, subject: str, limit: int = 501):
    _user(access)
    if kind == "me":
        filter_ = and_(MemoryNode.scope == "user", MemoryNode.owner_id.in_(access.identities))
    elif kind == "project" and subject in access.human_projects:
        filter_ = and_(MemoryNode.scope == "project", MemoryNode.scope_id == subject)
    else:
        raise LookupError("Knowledge page not found")
    stmt = (
        select(MemoryNode, func.count().over())
        .where(access.clause(MemoryNode), filter_, MemoryNode.is_current.is_(True),
               MemoryNode.deleted_at.is_(None), MemoryNode.parent_id.is_(None))
        .order_by(MemoryNode.updated_at.desc(), MemoryNode.id)
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()
    return [node for node, _total in rows], rows[0][1] if rows else 0


async def dream_memories(db: AsyncSession, access: Access, *, limit: int = 501):
    _user(access)
    stmt = (
        select(MemoryNode)
        .where(access.clause(MemoryNode), MemoryNode.is_current.is_(True),
               MemoryNode.deleted_at.is_(None), MemoryNode.parent_id.is_(None))
        .order_by(MemoryNode.updated_at.desc(), MemoryNode.id)
        .limit(limit)
    )
    return (await db.execute(stmt)).scalars().all()


async def shared_memories(db: AsyncSession, access: Access, *, text: str = "", scope: str = "",
                          audience: str = "mine", sort: str = "updated"):
    _user(access)
    filters = [
        access.clause(MemoryNode), MemoryNode.scope.in_(("project", "organizational", "campaign")),
        MemoryNode.is_current.is_(True), MemoryNode.deleted_at.is_(None),
        MemoryNode.parent_id.is_(None),
    ]
    if scope:
        filters.append(MemoryNode.scope == scope)
    if audience == "mine":
        filters.append(MemoryNode.owner_id.in_(access.identities))
    if text:
        filters.append(or_(MemoryNode.stub.ilike(f"%{text}%"), MemoryNode.content.ilike(f"%{text}%")))
    stmt = select(MemoryNode, func.count().over()).where(*filters)
    if sort == "title":
        stmt = stmt.order_by(MemoryNode.stub, MemoryNode.id)
    else:
        stmt = stmt.order_by(MemoryNode.updated_at.desc(), MemoryNode.id)
    rows = (await db.execute(stmt.limit(200))).all()
    return [node for node, _total in rows], rows[0][1] if rows else 0


async def open_questions(db: AsyncSession, access: Access, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    _user(access)
    if not ids:
        return {}
    stmt = select(ContradictionReport.memory_id).where(
        ContradictionReport.tenant_id == access.principal.tenant_id,
        ContradictionReport.memory_id.in_(ids), ContradictionReport.resolved.is_(False),
    )
    counts: dict[uuid.UUID, int] = {}
    for memory_id in (await db.execute(stmt)).scalars():
        counts[memory_id] = counts.get(memory_id, 0) + 1
    return counts
