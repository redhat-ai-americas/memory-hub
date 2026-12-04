"""Search playground against PostgreSQL + pgvector.

The playground must rank exactly as the shared Core pipeline that the MCP
``search_memory`` tool calls, and must never return a memory the person
cannot read: not in results, explain, counts or the keyword fallback.

    podman compose -f tests/integration/compose.yaml up -d
    cd memoryhub-ui/backend && pytest tests/test_search_pg.py
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from memoryhub_core.models.project import Project, ProjectMembership
from memoryhub_core.models.schemas import MemoryNodeCreate, MemoryNodeUpdate
from memoryhub_core.queries.identities import load_human_grants
from memoryhub_core.services.embeddings import MockEmbeddingService
from memoryhub_core.services.memory import create_memory, update_memory
from memoryhub_core.services.search import SearchOptions, SearchOutcome, human_search_grants, run_search
from memoryhub_core.services.search_trace import SearchTrace
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from src import search_adapter
from src.authorization import Access, Principal, get_access
from src.config import Settings, get_settings
from src.database import get_db
from src.main import app
from src.search_adapter import get_search_embedding, get_search_reranker
from tests.test_admin_privacy_pg import database  # noqa: F401

TENANT = "tenant-search"
OTHER = "tenant-search-other"
PROJECTS = ("kite-p", "harbor-p", "kite-other-p")
ADMINS = {"root"}


class DownEmbedding:
    async def embed(self, _text):
        from memoryhub_core.exceptions import EmbeddingServiceUnavailableError

        raise EmbeddingServiceUnavailableError("connection refused")


class FailingEmbedding:
    """The service answers, but with an error status (TEI returning HTTP 503)."""

    async def embed(self, _text):
        from memoryhub_core.exceptions import EmbeddingServiceError

        raise EmbeddingServiceError("Embedding request failed (HTTP 503)")


@pytest.fixture
async def sp(database):  # noqa: F811
    """kite-p: alice and root; harbor-p: bob only. Each person has personal notes."""
    async with database.begin() as conn:
        for table in ("audit_log", "contradiction_reports", "memory_relationships", "memory_nodes"):
            await conn.execute(text(f"delete from {table} where tenant_id in (:t, :o)"), {"t": TENANT, "o": OTHER})
        await conn.execute(text("delete from project_memberships where project_id = any(:p)"), {"p": list(PROJECTS)})
        await conn.execute(text("delete from projects where name = any(:p)"), {"p": list(PROJECTS)})
    sessions = async_sessionmaker(database, expire_on_commit=False)
    async with sessions() as db:
        db.add_all([Project(name="kite-p", tenant_id=TENANT, created_by="alice"),
                    Project(name="harbor-p", tenant_id=TENANT, created_by="bob"),
                    Project(name="kite-other-p", tenant_id=OTHER, created_by="alice")])
        await db.flush()
        for project, user, role in (("kite-p", "alice", "admin"), ("kite-p", "root", "admin"),
                                    ("harbor-p", "bob", "admin"), ("kite-other-p", "alice", "admin")):
            db.add(ProjectMembership(project_id=project, user_id=user, role=role, joined_by="seed"))
        await db.commit()
    embedding = MockEmbeddingService()
    who = {"name": "alice", "embedding": embedding}

    async def seed(content, *, scope="project", owner="alice", project="kite-p", weight=0.9, tenant=TENANT,
                   domains=None, parent=None, branch=None, content_type="experiential"):
        async with sessions() as db:
            created, _ = await create_memory(MemoryNodeCreate(
                content=content, scope=scope, owner_id=owner, actor_id=owner, weight=weight,
                scope_id=project if scope == "project" else None, domains=domains, parent_id=parent,
                branch_type=branch, content_type=content_type,
            ), db, embedding, tenant_id=tenant, skip_curation=True)
            return created

    async def access_for(name):
        principal = Principal(name, "admin" if name in ADMINS else "user", TENANT)
        async with sessions() as session:
            return await load_human_grants(session, Access(
                principal=principal, moderation_scopes={"project", "organizational"},
                admin_write_scopes={"organizational"},
            ))

    async def access_dep():
        return await access_for(who["name"])

    async def db_dep():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = db_dep
    app.dependency_overrides[get_access] = access_dep
    app.dependency_overrides[get_settings] = lambda: Settings(ui_tenant_id=TENANT, embedding_url="http://e.test")
    app.dependency_overrides[get_search_embedding] = lambda: who["embedding"]
    app.dependency_overrides[get_search_reranker] = lambda: None
    search_adapter._health_cache.clear()

    def act_as(name):
        who["name"] = name

    async def search(**body):
        response = await http.post("/api/search", json=body)
        assert response.status_code == 200, response.text
        return response.json()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield {"http": http, "seed": seed, "act_as": act_as, "search": search, "sessions": sessions,
               "embedding": embedding, "who": who, "access_for": access_for}
    app.dependency_overrides.clear()


def ids(payload):
    return [row["id"] for row in payload["results"]]


async def _corpus(sp):
    seed = sp["seed"]
    return {
        "alice_note": await seed("lighthouse maintenance schedule", scope="user", owner="alice"),
        "bob_note": await seed("lighthouse secret plan of bob", scope="user", owner="bob"),
        "kite": await seed("lighthouse beacon calibration for kite"),
        "kite_low": await seed("lighthouse lens cleaning notes", weight=0.3),
        "harbor": await seed("lighthouse harbor tide tables", owner="bob", project="harbor-p"),
        "org": await seed("lighthouse safety policy", scope="organizational", owner="root"),
        "foreign": await seed("lighthouse in another tenant", tenant=OTHER, project="kite-other-p"),
    }


async def test_search_uses_tenant_defaults_unless_request_overrides_them(sp, monkeypatch):
    await _corpus(sp)
    original = search_adapter.user_prefs.tenant_policy

    async def custom_policy(*args):
        policy = await original(*args)
        policy["retrieval"]["max_results"] = 1
        return policy

    monkeypatch.setattr(search_adapter.user_prefs, "tenant_policy", custom_policy)
    assert len(ids(await sp["search"](query="lighthouse"))) == 1
    assert len(ids(await sp["search"](query="lighthouse", max_results=10))) > 1


async def test_results_and_counts_follow_human_visibility(sp):
    c = await _corpus(sp)
    payload = await sp["search"](query="lighthouse", max_results=50)
    assert set(ids(payload)) == {str(c[k].id) for k in ("alice_note", "kite", "kite_low", "org")}
    assert payload["total_matching"] == 4
    assert "bob" not in payload["assembled_context"]

    sp["act_as"]("root")
    payload = await sp["search"](query="lighthouse secret plan of bob", max_results=50)
    assert set(ids(payload)) == {str(c[k].id) for k in ("kite", "kite_low", "org")}
    assert payload["total_matching"] == 3
    assert all(row["owner_id"] is None for row in payload["results"])
    explain = await sp["search"](query="lighthouse", explain=[str(c["bob_note"].id), str(uuid.uuid4())])
    assert [e["stage"] for e in explain["explain"]] == ["missing", "missing"]
    assert explain["explain"][0]["detail"] == explain["explain"][1]["detail"]
    assert (await sp["http"].post("/api/search", json={"query": "x", "identity": "alice"})).status_code == 403


async def test_playground_ranks_exactly_like_the_shared_pipeline(sp):
    c = await _corpus(sp)
    await sp["seed"]("lighthouse beacon wiring", domains=["electrical"])
    cases = [
        {},
        {"domains": ["electrical"]},
        {"scope": "project"},
        {"project": "kite-p"},
        {"weight_threshold": 0.5},
        {"focus": "beacon calibration", "session_focus_weight": 0.6},
        {"disabled_signals": ["keyword"]},
    ]
    for options in cases:
        payload = await sp["search"](query="lighthouse beacon", max_results=20, **options)
        access = await sp["access_for"]("alice")
        async with sp["sessions"]() as db:
            grants = await human_search_grants(db, access, options.get("project"))
            outcome = await run_search(db, sp["embedding"], SearchOptions(
                query="lighthouse beacon", max_results=20, **{
                    k: v for k, v in options.items() if k != "project"
                },
            ), grants)
        assert ids(payload) == [str(item.id) for item, _ in outcome.results], options
        assert payload["total_matching"] == outcome.total_matching, options
    assert str(c["harbor"].id) not in ids(await sp["search"](query="lighthouse harbor", project="kite-p"))
    assert (await sp["http"].post("/api/search", json={"query": "x", "project": "harbor-p"})).status_code == 404


async def test_filters_and_response_modes_change_results(sp):
    c = await _corpus(sp)
    search = sp["search"]
    assert set(ids(await search(query="lighthouse", scope="organizational"))) == {str(c["org"].id)}
    project = await search(query="lighthouse", project="kite-p", max_results=50)
    assert {row["scope"] for row in project["results"]} == {"project", "user", "organizational"}
    assert {row["scope_id"] for row in project["results"] if row["scope"] == "project"} == {"kite-p"}

    stubs = await search(query="lighthouse", weight_threshold=0.5, max_results=50)
    low = next(r for r in stubs["results"] if r["id"] == str(c["kite_low"].id))
    assert (low["delivery"], low["content"]) == ("stub", None)
    assert {r["delivery"] for r in (await search(query="lighthouse", mode="index"))["results"]} == {"stub"}
    full_only = await search(query="lighthouse", mode="full_only", weight_threshold=0.95, max_response_tokens=1)
    assert {r["delivery"] for r in full_only["results"]} == {"full"}

    open_cap = await search(query="lighthouse", max_response_tokens=0, max_results=50)
    cap = open_cap["results"][0]["tokens"] + 5
    tight = await search(query="lighthouse", max_response_tokens=cap, max_results=50)
    assert ids(tight) == ids(open_cap)  # degraded, never dropped
    deliveries = [r["delivery"] for r in tight["results"]]
    assert deliveries[0] == "full" and "stub" in deliveries
    first_stub = deliveries.index("stub")
    assert all(d == "stub" for d in deliveries[first_stub:])
    assert tight["funnel"][-1]["downgraded"] == sum(r["downgraded"] for r in tight["results"]) > 0

    async with sp["sessions"]() as db:
        await update_memory(c["kite"].id, MemoryNodeUpdate(content="lighthouse beacon recalibrated"), db,
                            sp["embedding"], actor_id="alice", driver_id="alice")
    current = await search(query="lighthouse beacon", max_results=50)
    history = await search(query="lighthouse beacon", max_results=50, current_only=False)
    assert str(c["kite"].id) not in ids(current)
    assert next(r for r in history["results"] if r["id"] == str(c["kite"].id))["historical"] is True


async def test_branches_are_dropped_or_nested_like_search_memory(sp):
    parent = await sp["seed"]("lighthouse rotation design")
    branch = await sp["seed"]("lighthouse rotation rationale", parent=parent.id, branch="rationale")
    dropped = await sp["search"](query="lighthouse rotation")
    assert str(parent.id) in ids(dropped) and str(branch.id) not in ids(dropped)
    nested = await sp["search"](query="lighthouse rotation", include_branches=True,
                                explain=[str(branch.id)])
    row = next(r for r in nested["results"] if r["id"] == str(parent.id))
    assert [b["id"] for b in row["branches"]] == [str(branch.id)]
    assert nested["explain"][0]["stage"] == "branch"
    explained = await sp["search"](query="lighthouse rotation", explain=[str(branch.id)])
    assert explained["explain"][0]["stage"] == "branch_dropped"


async def test_pages_are_disjoint_and_follow_one_ranking(sp):
    for i in range(7):
        await sp["seed"](f"lighthouse keeper log entry {i}")
    everything = ids(await sp["search"](query="lighthouse keeper log", max_results=7))
    first = await sp["search"](query="lighthouse keeper log", max_results=3)
    second = await sp["search"](query="lighthouse keeper log", max_results=3, offset=3)
    assert ids(first) + ids(second) == everything[:6]
    assert [r["rank"] for r in second["results"]] == [4, 5, 6]
    assert first["has_more"] and first["next_offset"] == 3 and first["total_matching"] == 7
    explain = await sp["search"](query="lighthouse keeper log", max_results=3, explain=[everything[5]])
    assert explain["explain"][0]["stage"] == "after_page" and explain["explain"][0]["rank"] == 6
    response = await sp["http"].post("/api/search", json={"query": "x", "max_results": 150, "offset": 100})
    assert response.status_code == 422


async def test_parent_on_later_page_does_not_shift_pagination(sp, monkeypatch):
    parent = await sp["seed"]("lighthouse parent")
    child = await sp["seed"]("lighthouse child", parent=parent.id, branch="rationale")
    first_note = await sp["seed"]("lighthouse first")
    second_note = await sp["seed"]("lighthouse second")
    ranked = [(node, 1.0 - rank / 10) for rank, node in enumerate(
        (child, first_note, second_note, parent)
    )]
    cuts = []

    async def ranked_search(_db, _embedding, options, _grants, *, trace, **_kwargs):
        cuts.append(options.max_results)
        trace.pool = len(ranked)
        trace.record_order(ranked, options.max_results)
        return SearchOutcome(results=ranked[:options.max_results], total_matching=len(ranked))

    monkeypatch.setattr(search_adapter, "run_search", ranked_search)
    pages = [await sp["search"](query="lighthouse", max_results=1, offset=offset)
             for offset in range(3)]
    assert cuts == [200, 200, 200]
    assert [ids(page) for page in pages] == [
        [str(first_note.id)], [str(second_note.id)], [str(parent.id)],
    ]
    assert [page["next_offset"] for page in pages] == [1, 2, None]


async def test_result_cap_never_advertises_an_unreachable_page(sp, monkeypatch):
    note = await sp["seed"]("lighthouse cap")
    ranked = [(note, 1.0)] * 200

    async def capped_search(_db, _embedding, options, _grants, *, trace, **_kwargs):
        trace.pool = 201
        trace.record_order(ranked, options.max_results)
        return SearchOutcome(results=ranked[:options.max_results], total_matching=201)

    monkeypatch.setattr(search_adapter, "run_search", capped_search)
    last = await sp["search"](query="lighthouse", max_results=1, offset=199)
    assert last["returned"] == 1
    assert last["has_more"] is False
    assert last["next_offset"] is None


async def test_explain_reports_ranking_signals(sp):
    c = await _corpus(sp)
    payload = await sp["search"](query="lighthouse beacon", explain=[str(c["kite"].id)])
    assert payload["ranking_path"] == "plain" and set(payload["weights"]) == {"query", "keyword"}
    top = payload["results"][0]
    assert top["signals"]["query"]["rank"] >= 1 and top["top_signal"] in ("query", "keyword")
    assert payload["explain"][0]["stage"] == "returned" and payload["explain"][0]["signals"]
    assert payload["rerank"] == "not_configured"
    focused = await sp["search"](query="lighthouse", focus="beacon calibration")
    assert focused["ranking_path"] == "focus" and "focus" in focused["results"][0]["signals"]
    assert focused["pivot"] is not None
    no_keyword = await sp["search"](query="lighthouse", disabled_signals=["keyword"], rerank=False)
    assert "keyword" not in no_keyword["weights"] and no_keyword["rerank"] == "off"
    assert all("keyword" not in r["signals"] for r in no_keyword["results"])
    assert [s["key"] for s in payload["funnel"]] == ["matched", "filters", "limit", "rbac", "page", "weight",
                                                     "budget"]


async def test_embedding_outage_falls_back_visibly_without_widening_visibility(sp):
    c = await _corpus(sp)
    sp["who"]["embedding"] = DownEmbedding()
    payload = await sp["search"](query="lighthouse", max_results=50)
    assert payload["retrieval"] == "text" and "connection refused" in payload["fallback_reason"]
    assert set(ids(payload)) == {str(c[k].id) for k in ("alice_note", "kite", "kite_low", "org")}


    assert payload["ranking_path"] == "keyword"
    health = await sp["http"].get("/api/search/health")
    assert health.status_code == 200
    assert health.json()["embedding"]["available"] is False and health.json()["retrieval"] == "text"
    assert health.json()["reranker"]["configured"] is False and health.json()["rerank"] == "not_configured"

    sp["who"]["embedding"] = FailingEmbedding()
    payload = await sp["search"](query="lighthouse", max_results=50)
    assert payload["retrieval"] == "text" and "HTTP 503" in payload["fallback_reason"]
    assert set(ids(payload)) == {str(c[k].id) for k in ("alice_note", "kite", "kite_low", "org")}


async def test_keyword_fallback_counts_matches_and_stops_at_the_last_page(sp):
    await _corpus(sp)
    sp["who"]["embedding"] = DownEmbedding()

    missing = await sp["search"](query="unfindabletokenxyz", max_results=2)
    assert missing["retrieval"] == "text"
    assert missing["total_matching"] == 0
    assert missing["results"] == []
    assert missing["has_more"] is False and missing["next_offset"] is None

    first = await sp["search"](query="lighthouse", max_results=2)
    second = await sp["search"](query="lighthouse", max_results=2, offset=first["next_offset"])
    assert first["total_matching"] == second["total_matching"] == 4
    assert first["has_more"] is True
    assert second["has_more"] is False and second["next_offset"] is None
    assert set(ids(first)).isdisjoint(ids(second))


async def test_health_reports_a_working_embedding_service(sp):
    health = (await sp["http"].get("/api/search/health")).json()
    assert health["embedding"]["available"] is True and health["fallback"] is None
    assert isinstance(datetime.fromisoformat(health["checked_at"]).astimezone(UTC), datetime)


async def test_snippet_shows_the_equivalent_agent_call(sp):
    payload = await sp["search"](query="lighthouse", project="kite-p", graph_depth=2, max_results=5,
                                 disabled_signals=["keyword"])
    mcp = payload["snippet"]["mcp"]
    assert mcp.startswith('search_memory(query="lighthouse", owner_id="", max_results=5')
    for part in ('project_id="kite-p"', "graph_depth=2", "raw_results=True", 'disabled_signals=["keyword"]'):
        assert part in mcp
    assert "graph_depth" not in payload["snippet"]["sdk"]
    assert payload["snippet"]["sdk_unsupported"] == ["graph_depth"]


async def test_trace_is_optional_and_holds_only_visible_candidates(sp):
    c = await _corpus(sp)
    access = await sp["access_for"]("alice")
    trace = SearchTrace()
    async with sp["sessions"]() as db:
        grants = await human_search_grants(db, access)
        plain = await run_search(db, sp["embedding"], SearchOptions(query="lighthouse", max_results=50), grants)
        traced = await run_search(db, sp["embedding"], SearchOptions(query="lighthouse", max_results=50), grants,
                                  trace=trace)
    assert [i.id for i, _ in plain.results] == [i.id for i, _ in traced.results]
    assert c["bob_note"].id not in trace.ranks and c["foreign"].id not in trace.ranks
    assert c["harbor"].id not in trace.ranks
