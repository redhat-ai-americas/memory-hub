# ruff: noqa: F811 - shared fixtures are imported from test_admin_privacy_pg
"""Knowledge documents and packs use one Core visibility boundary."""

import uuid

import pytest
from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.knowledge import KnowledgeDocument
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.models.project import ProjectMembership
from sqlalchemy import select, update

from tests.test_admin_privacy_pg import TENANT, database, env  # noqa: F401


async def test_document_versions_extraction_and_source_visibility(env):
    http, act_as = env["http"], env["act_as"]
    created = await http.post("/api/documents", json={
        "title": "Atlas guide", "body": "Calibrate torque to 17 Nm\nCheck sensor weekly",
        "mime": "text/plain", "project": "atlas-p",
    })
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]
    detail = (await http.get(f"/api/documents/{document_id}")).json()
    assert detail["version"] == 1 and len(detail["passages"]) == 2
    span = detail["passages"][0]
    extracted = await http.post(f"/api/documents/{document_id}/memories", json={
        "spans": [{"start": span["start"], "end": span["end"], "content": span["text"]}],
        "scope": "project", "scope_id": "atlas-p", "weight": 0.7,
    })
    assert extracted.status_code == 200, extracted.text
    memory_id = extracted.json()["created"][0]
    source = (await http.get(f"/api/memory/{memory_id}/source")).json()
    assert source["linked"] is True and source["document_id"] == document_id
    updated = await http.put(f"/api/documents/{document_id}", json={
        "body": "Check sensor weekly\nCalibrate torque to 17 Nm",
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["reprocessed"]["moved"] == 1
    assert (await http.get(f"/api/documents/{document_id}")).json()["version"] == 2
    assert (await http.get(f"/api/memory/{memory_id}/source")).json()["status"] == "moved"
    act_as("carol")
    assert (await http.get(f"/api/documents/{document_id}")).status_code == 200
    assert (await http.put(f"/api/documents/{document_id}", json={"title": "Other"})).status_code == 403
    act_as("dana")
    assert (await http.get(f"/api/documents/{document_id}")).status_code == 404
    assert (await http.get(f"/api/memory/{memory_id}/source")).status_code == 404
    act_as("admin", "admin")
    assert (await http.get("/api/documents")).status_code == 403
    async with env["sessions"]() as db:
        events = (await db.execute(select(AuditLog).where(
            AuditLog.tenant_id == TENANT, AuditLog.event_type == "knowledge.memory_extracted",
        ))).scalars().all()
        assert len(events) == 1 and events[0].memory_id == uuid.UUID(memory_id)


async def test_pack_sharing_never_exposes_personal_pins_or_agents(env):
    http, act_as = env["http"], env["act_as"]
    personal = await env["seed"]("Private calibration preference", scope="user", owner="alice", actor="alice")
    project = await env["seed"]("Atlas calibration procedure", scope="project")
    rejected = await http.post("/api/context-packs", json={
        "name": "Unsafe", "visibility": "project", "project": "atlas-p",
        "pinned": [str(personal.id)],
    })
    assert rejected.status_code == 422, rejected.text
    created = await http.post("/api/context-packs", json={
        "name": "Atlas pack", "visibility": "project", "project": "atlas-p",
        "pinned": [str(project.id)], "agents": ["alice-agent"],
    })
    assert created.status_code == 201, created.text
    pack_id = created.json()["id"]
    own = (await http.get(f"/api/context-packs/{pack_id}")).json()
    assert own["agents"] == ["alice-agent"] and own["render"]["items"][0]["id"] == str(project.id)
    act_as("carol")
    shared = (await http.get(f"/api/context-packs/{pack_id}")).json()
    assert shared["read_only"] is True and shared["agents"] == []
    assert shared["render"]["items"][0]["id"] == str(project.id)
    assert (await http.patch(f"/api/context-packs/{pack_id}", json={"name": "Changed"})).status_code == 403
    act_as("dana")
    assert (await http.get(f"/api/context-packs/{pack_id}")).status_code == 404


async def test_living_pages_include_only_readable_memories(env):
    http, act_as = env["http"], env["act_as"]
    own = await env["seed"]("Alice prefers metric units", scope="user", owner="alice", actor="alice")
    project = await env["seed"]("Atlas uses metric bolts", scope="project")
    index = (await http.get("/api/knowledge")).json()
    assert {item["id"] for item in index["items"]} == {"me", "atlas-p"}
    mine = (await http.get("/api/knowledge/me/me")).json()
    assert mine["source_count"] == 1 and mine["highlights"][0]["memory_id"] == str(own.id)
    page = (await http.get("/api/knowledge/project/atlas-p")).json()
    assert page["source_count"] == 1 and page["highlights"][0]["memory_id"] == str(project.id)
    act_as("dana")
    assert (await http.get("/api/knowledge/project/atlas-p")).status_code == 404
    act_as("admin", "admin")
    assert (await http.get("/api/knowledge")).status_code == 403


async def test_shared_knowledge_filters_before_counting(env):
    http, act_as = env["http"], env["act_as"]
    shared = await env["seed"]("Atlas torque reference", scope="project")
    await env["seed"]("Alice's private torque note", scope="user", owner="alice", actor="alice")
    await env["seed"]("Organization torque policy", scope="organizational", owner="admin")
    all_rows = (await http.get("/api/knowledge/shared", params={"audience": "all", "q": "torque"})).json()
    assert all_rows["total"] == 2
    assert str(shared.id) in {row["id"] for row in all_rows["items"]}
    assert all(row["scope"] != "user" for row in all_rows["items"])
    act_as("dana")
    other = (await http.get("/api/knowledge/shared", params={"audience": "all", "q": "torque"})).json()
    assert other["total"] == 1 and other["items"][0]["scope"] == "organizational"
    act_as("admin", "admin")
    assert (await http.get("/api/knowledge/shared")).status_code == 403


async def test_document_extracts_edited_passage_and_rejects_stale_version(env):
    http = env["http"]
    created = await http.post("/api/documents", json={
        "title": "Atlas checklist", "body": "# Calibration\nSet torque to 17 Nm", "mime": "text/markdown",
    })
    assert created.status_code == 201, created.text
    doc_id = created.json()["id"]
    detail = (await http.get(f"/api/documents/{doc_id}")).json()
    passage = detail["passages"][1]
    extracted = await http.post(f"/api/documents/{doc_id}/memories", json={
        "version": 1, "spans": [{"start": passage["start"], "end": passage["end"],
                                 "content": "Torque is 17 Nm"}],
        "scope": "user", "weight": 0.7,
    })
    assert extracted.status_code == 200, extracted.text
    memory_id = extracted.json()["created"][0]
    assert (await http.get(f"/api/memory/{memory_id}/source")).json()["status"] == "ok"
    assert (await http.put(f"/api/documents/{doc_id}", json={"body": "Set torque to 17 Nm"})).status_code == 200
    stale = await http.post(f"/api/documents/{doc_id}/memories", json={
        "version": 1, "spans": [{"start": 0, "end": 5}], "scope": "user", "weight": 0.7,
    })
    assert stale.status_code == 422


async def test_document_audit_failure_rolls_back_creation(env, monkeypatch):
    from memoryhub_core.services import knowledge_documents

    def broken_audit(*args, **kwargs):
        raise RuntimeError("audit failed")

    monkeypatch.setattr(knowledge_documents, "stage_event", broken_audit)
    with pytest.raises(RuntimeError, match="audit failed"):
        await env["http"].post("/api/documents", json={"title": "Will fail", "body": "text"})
    async with env["sessions"]() as db:
        rows = (await db.execute(select(KnowledgeDocument).where(
            KnowledgeDocument.tenant_id == TENANT,
            KnowledgeDocument.title == "Will fail",
        ))).scalars().all()
        assert rows == []


async def test_extraction_audit_failure_rolls_back_memory(env, monkeypatch):
    from memoryhub_core.services import knowledge_documents

    created = await env["http"].post("/api/documents", json={
        "title": "Extraction rollback", "body": "Sensor calibration procedure",
    })
    assert created.status_code == 201
    document_id = created.json()["id"]

    def broken_audit(*args, **kwargs):
        if kwargs.get("event_type") == "knowledge.memory_extracted":
            raise RuntimeError("audit failed")
        return None

    monkeypatch.setattr(knowledge_documents, "stage_event", broken_audit)
    with pytest.raises(RuntimeError, match="audit failed"):
        await env["http"].post(f"/api/documents/{document_id}/memories", json={
            "version": 1, "spans": [{"start": 0, "end": 28}],
            "scope": "user", "weight": 0.7,
        })
    async with env["sessions"]() as db:
        rows = (await db.execute(select(MemoryNode).where(
            MemoryNode.tenant_id == TENANT,
            MemoryNode.metadata_["document_id"].astext == document_id,
        ))).scalars().all()
        assert rows == []


async def test_project_viewer_cannot_publish_documents_or_packs(env):
    http = env["http"]
    existing = await http.post("/api/documents", json={
        "title": "Before role change", "body": "Shared text", "project": "atlas-p",
    })
    assert existing.status_code == 201
    document_id = existing.json()["id"]
    async with env["sessions"]() as db:
        await db.execute(update(ProjectMembership).where(
            ProjectMembership.project_id == "atlas-p", ProjectMembership.user_id == "alice",
        ).values(role="viewer"))
        await db.commit()
    assert (await http.put(f"/api/documents/{document_id}", json={"body": "Changed"})).status_code == 403
    assert (await http.delete(f"/api/documents/{document_id}")).status_code == 403
    created = await http.post("/api/documents", json={
        "title": "No write", "body": "Not published", "project": "atlas-p",
    })
    assert created.status_code == 403
    pack = await http.post("/api/context-packs", json={
        "name": "No sharing", "visibility": "project", "project": "atlas-p",
    })
    assert pack.status_code == 403
