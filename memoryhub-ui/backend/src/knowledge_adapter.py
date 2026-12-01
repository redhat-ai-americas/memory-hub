"""Thin HTTP adapter for Core Knowledge documents, pages and context packs."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from memoryhub_core.services import context_packs, knowledge_documents, knowledge_pages
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import AccessDep
from src.core_errors import invoke_core as _invoke
from src.database import get_db
from src.human_adapters import EmbeddingDep

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]


class DocumentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=2_000_000)
    mime: str = "text/plain"
    project: str | None = None


class DocumentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=255)
    body: str | None = Field(default=None, min_length=1, max_length=2_000_000)


class PassageSpan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: int
    end: int
    content: str | None = None


class ExtractMemories(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spans: list[PassageSpan] = Field(max_length=50)
    scope: Literal["user", "project"]
    scope_id: str | None = None
    weight: float = Field(ge=0, le=1)
    domains: list[str] | None = None
    version: int | None = Field(default=None, ge=1)


class PackCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    pinned: list[str] = Field(default_factory=list, max_length=100)
    queries: list[dict] = Field(default_factory=list, max_length=10)
    token_budget: int = Field(default=4000, ge=100, le=100000)
    visibility: Literal["private", "project"] = "private"
    project: str | None = None
    agents: list[str] = Field(default_factory=list)


class PackUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    pinned: list[str] | None = Field(default=None, max_length=100)
    queries: list[dict] | None = Field(default=None, max_length=10)
    token_budget: int | None = Field(default=None, ge=100, le=100000)
    visibility: Literal["private", "project"] | None = None
    project: str | None = None
    agents: list[str] | None = None


def _pack_fields(body: BaseModel) -> dict:
    fields = body.model_dump(exclude_unset=True)
    if "project" in fields:
        fields["project_id"] = fields.pop("project")
    return fields


@router.get("/api/knowledge")
async def knowledge_index(db: DbDep, access: AccessDep):
    return {"items": await _invoke(knowledge_pages.index, db, access)}


@router.get("/api/knowledge/shared")
async def shared_knowledge(db: DbDep, access: AccessDep,
                           q: str = Query(default="", max_length=200),
                           scope: str = "", audience: Literal["mine", "all"] = "mine",
                           sort: Literal["updated", "title"] = "updated"):
    return await _invoke(knowledge_pages.shared, db, access, q=q, scope=scope,
                         audience=audience, sort=sort)


@router.get("/api/knowledge/{kind}/{subject}")
async def knowledge_page(kind: Literal["me", "project"], subject: str, db: DbDep, access: AccessDep):
    return await _invoke(knowledge_pages.page, db, access, kind=kind, subject=subject)


@router.get("/api/documents")
async def documents(db: DbDep, access: AccessDep):
    return {"items": await _invoke(knowledge_documents.list_documents, db, access)}


@router.post("/api/documents", status_code=201)
async def create_document(body: DocumentCreate, db: DbDep, access: AccessDep):
    doc = await _invoke(knowledge_documents.create_document, db, access, **body.model_dump())
    return {"id": str(doc.id)}


@router.get("/api/documents/{document_id}")
async def document(document_id: uuid.UUID, db: DbDep, access: AccessDep):
    return await _invoke(knowledge_documents.get_document, db, access, document_id)


@router.put("/api/documents/{document_id}")
async def update_document(document_id: uuid.UUID, body: DocumentUpdate, db: DbDep, access: AccessDep):
    return await _invoke(knowledge_documents.update_document, db, access, document_id,
                         **body.model_dump(exclude_unset=True))


@router.delete("/api/documents/{document_id}", status_code=204)
async def delete_document(document_id: uuid.UUID, db: DbDep, access: AccessDep):
    await _invoke(knowledge_documents.delete_document, db, access, document_id)


@router.post("/api/documents/{document_id}/memories")
async def extract_document_memories(document_id: uuid.UUID, body: ExtractMemories, db: DbDep,
                                    access: AccessDep, embedding: EmbeddingDep):
    values = body.model_dump()
    values["spans"] = [span.model_dump() for span in body.spans]
    return await _invoke(knowledge_documents.extract_memories, db, access, document_id,
                         embedding=embedding, **values)


@router.get("/api/memory/{memory_id}/source")
async def memory_source(memory_id: uuid.UUID, db: DbDep, access: AccessDep):
    return await _invoke(knowledge_documents.memory_source, db, access, memory_id)


@router.get("/api/context-packs")
async def packs(db: DbDep, access: AccessDep):
    return {"items": await _invoke(context_packs.list_packs, db, access)}


@router.post("/api/context-packs", status_code=201)
async def create_pack(body: PackCreate, db: DbDep, access: AccessDep):
    pack = await _invoke(context_packs.create_pack, db, access, _pack_fields(body))
    return {"id": str(pack.id)}


@router.get("/api/context-packs/{pack_id}/markdown")
async def pack_markdown(pack_id: uuid.UUID, db: DbDep, access: AccessDep, embedding: EmbeddingDep):
    rendered = await _invoke(context_packs.render_pack, db, access, pack_id, embedding)
    return Response(rendered["markdown"], media_type="text/markdown; charset=utf-8")


@router.get("/api/context-packs/{pack_id}")
async def pack(pack_id: uuid.UUID, db: DbDep, access: AccessDep, embedding: EmbeddingDep):
    return await _invoke(context_packs.get_pack, db, access, pack_id, embedding)


@router.patch("/api/context-packs/{pack_id}")
async def update_pack(pack_id: uuid.UUID, body: PackUpdate, db: DbDep, access: AccessDep):
    await _invoke(context_packs.update_pack, db, access, pack_id, _pack_fields(body))
    return {"ok": True}


@router.delete("/api/context-packs/{pack_id}", status_code=204)
async def delete_pack(pack_id: uuid.UUID, db: DbDep, access: AccessDep):
    await _invoke(context_packs.delete_pack, db, access, pack_id)
