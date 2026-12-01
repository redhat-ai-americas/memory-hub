"""Search playground: the agent search pipeline for one dashboard person.

Retrieval, ranking, counting and boosts come from
``memoryhub_core.services.search.run_search``, the same pipeline the MCP
``search_memory`` tool uses. Grants come from the person's direct
memberships (``queries.search.human_search_grants``) and every returned row
is rechecked (``queries.search.readable``) before content leaves the BFF.
This module adds pagination, the explain output and the equivalent calls.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from memoryhub_core.exceptions import (
    EmbeddingContentTooLargeError,
    EmbeddingServiceError,
    EmbeddingServiceUnavailableError,
    ProjectNotFoundError,
)
from memoryhub_core.models.schemas import MemoryNodeRead
from memoryhub_core.queries import retrieval_ops as retrieval_queries
from memoryhub_core.queries import search as search_queries
from memoryhub_core.services import user_prefs
from memoryhub_core.services import retrieval_ops
from memoryhub_core.services.rerank import HttpRerankerService
from memoryhub_core.services.search import (
    MAX_RESULTS,
    SearchOptions,
    TokenBudget,
    apply_index_mode,
    human_search_grants,
    run_search,
    split_branches,
)
from memoryhub_core.services.search_trace import SearchTrace
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.authorization import AccessDep
from src.config import Settings, get_settings
from src.database import get_db
from src.human_adapters import _cached_embedding_service
from src.search_snippet import search_snippets

router = APIRouter()
DbDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
Signal = Literal["reranker", "focus", "keyword", "domain", "graph"]
Name = Annotated[str, Field(min_length=1, max_length=255)]

HEALTH_TTL_SECONDS = 30.0
HEALTH_TIMEOUT_SECONDS = 5.0


class SearchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=8000)
    # Filters
    scope: Literal["user", "project", "campaign", "role", "organizational", "enterprise"] | None = None
    project: str | None = Field(default=None, max_length=255)
    identity: str | None = Field(default=None, max_length=255)
    domains: list[Name] | None = Field(default=None, max_length=20)
    entities: list[Name] | None = Field(default=None, max_length=20)
    content_type: Literal["experiential", "knowledge", "behavioral", "procedural"] | None = None
    source: str | None = Field(default=None, max_length=64)
    exclude_source: str | None = Field(default=None, max_length=64)
    current_only: bool = True
    weight_threshold: float = Field(default=0.0, ge=0, le=1)
    temporal_status: Literal["current", "expired", "expiring_soon", "all"] | None = None
    # Ranking
    focus: str | None = Field(default=None, max_length=8000)
    session_focus_weight: float = Field(default=0.4, ge=0, le=1)
    rerank: bool = True
    domain_boost_weight: float = Field(default=0.3, ge=0, le=1)
    graph_depth: int = Field(default=0, ge=0, le=3)
    graph_relationship_types: list[Name] | None = Field(default=None, max_length=10)
    graph_boost_weight: float = Field(default=0.2, ge=0, le=1)
    disabled_signals: list[Signal] = Field(default_factory=list)
    retrieval_unit: Literal["facts", "chunks", "parents", "auto"] | None = None
    return_chunks: bool = False
    # Response
    mode: Literal["full", "index", "full_only"] = "full"
    max_results: int = Field(default=10, ge=1, le=MAX_RESULTS)
    offset: int = Field(default=0, ge=0, lt=MAX_RESULTS)
    max_response_tokens: int = Field(default=4000, ge=0, le=200000)
    include_branches: bool = False
    explain: list[uuid.UUID] = Field(default_factory=list, max_length=100)


class _Unconfigured:
    """Embedding stand-in when no service is configured: search falls back visibly."""

    async def embed(self, _text: str):
        raise EmbeddingServiceUnavailableError("not configured")


@lru_cache(maxsize=4)
def _cached_reranker(url: str) -> HttpRerankerService:
    return HttpRerankerService(url)


def get_search_embedding(settings: SettingsDep):
    return _cached_embedding_service(settings.embedding_url) if settings.embedding_url else _Unconfigured()


def get_search_reranker(settings: SettingsDep):
    return _cached_reranker(settings.reranker_url) if settings.reranker_url else None


SearchEmbeddingDep = Annotated[Any, Depends(get_search_embedding)]
SearchRerankerDep = Annotated[Any, Depends(get_search_reranker)]


def _tokens(item) -> int:
    """search_memory's estimate: serialized entry length / 4."""
    return max(1, len(json.dumps(item.model_dump(mode="json"), default=str)) // 4)


def _signals(trace: SearchTrace, memory_id: uuid.UUID) -> tuple[dict, str | None]:
    contributions = trace.contributions(memory_id)
    if not contributions:
        return {}, None
    ranks = trace.ranks[memory_id]
    signals = {name: {"rank": ranks[name], "contribution": round(value, 6)}
               for name, value in contributions.items()}
    return signals, max(contributions, key=contributions.get)


def _rerank_status(body: SearchBody, reranker, trace: SearchTrace, retrieval: str) -> str:
    if not body.rerank or "reranker" in body.disabled_signals:
        return "off"
    if reranker is None:
        return "not_configured"
    if trace.reranked:
        return "on"
    return "unavailable" if trace.pool or retrieval != "vector" else "off"


def _options(body: SearchBody) -> SearchOptions:
    disabled = set(body.disabled_signals) | ({"reranker"} if not body.rerank else set())
    return SearchOptions(
        query=body.query, scope=body.scope, owner_id=body.identity,
        # Normalize branches before slicing a page. A page-dependent retrieval
        # cut would change the top-level order when a parent appears later.
        max_results=MAX_RESULTS, weight_threshold=body.weight_threshold,
        current_only=body.current_only, mode=body.mode, focus=body.focus,
        session_focus_weight=body.session_focus_weight, domains=body.domains,
        domain_boost_weight=body.domain_boost_weight, graph_depth=body.graph_depth,
        graph_relationship_types=body.graph_relationship_types, graph_boost_weight=body.graph_boost_weight,
        entities=body.entities, return_chunks=body.return_chunks, retrieval_unit=body.retrieval_unit,
        content_type=body.content_type, source=body.source, exclude_source=body.exclude_source,
        temporal_status=body.temporal_status, disabled_signals=sorted(disabled) or None,
    )


def _snippet_options(body: SearchBody, options: SearchOptions) -> dict[str, Any]:
    return {
        "scope": body.scope, "owner_id": body.identity, "max_results": body.max_results,
        "weight_threshold": body.weight_threshold, "current_only": body.current_only, "mode": body.mode,
        "max_response_tokens": body.max_response_tokens, "include_branches": body.include_branches,
        "focus": body.focus, "session_focus_weight": body.session_focus_weight,
        "domain_boost_weight": body.domain_boost_weight, "project_id": body.project, "domains": body.domains,
        "graph_depth": body.graph_depth, "graph_relationship_types": body.graph_relationship_types,
        "graph_boost_weight": body.graph_boost_weight, "entities": body.entities,
        "return_chunks": body.return_chunks, "retrieval_unit": body.retrieval_unit,
        "content_type": body.content_type, "source": body.source, "exclude_source": body.exclude_source,
        "temporal_status": body.temporal_status, "disabled_signals": options.disabled_signals,
    }


@router.post("/api/search")
async def human_search(body: SearchBody, db: DbDep, access: AccessDep, embedding: SearchEmbeddingDep,
                       reranker: SearchRerankerDep):
    """Run the agent search pipeline with the person's grants; recheck every returned row."""
    retrieval = (await user_prefs.tenant_policy(db, access.principal.tenant_id))["retrieval"]
    defaults = {
        "max_results": retrieval["max_results"],
        "session_focus_weight": retrieval["session_focus_weight"],
        "weight_threshold": retrieval["full_content_threshold"],
        "max_response_tokens": retrieval["max_response_tokens"],
    }
    body = body.model_copy(update={key: value for key, value in defaults.items()
                                   if key not in body.model_fields_set})
    if body.offset + body.max_results > MAX_RESULTS:
        raise HTTPException(status_code=422, detail=f"offset + max_results must not exceed {MAX_RESULTS}")
    access.forbid_person_filter(body.identity)
    if body.identity and access.principal.role == "user" and body.identity not in access.identities:
        raise HTTPException(status_code=404, detail="Identity not found")
    try:
        grants = await human_search_grants(db, access, body.project)
    except ProjectNotFoundError:
        raise HTTPException(status_code=404, detail="Project not found") from None
    options = _options(body)
    try:
        options.validate()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    trace = SearchTrace()
    start = time.monotonic()
    try:
        outcome = await run_search(db, embedding, options, grants, reranker=reranker, trace=trace,
                                   keyword_fallback=True)
    except EmbeddingContentTooLargeError as exc:
        raise HTTPException(status_code=422, detail=f"Query is too long for the embedding model "
                                                    f"({exc.content_length} characters)") from None
    except EmbeddingServiceError as exc:
        raise HTTPException(status_code=502, detail=f"Search failed: {exc}") from None
    retrieval_ms = round((time.monotonic() - start) * 1000, 2)

    ranked = apply_index_mode(outcome.results, body.mode)
    start = time.monotonic()
    allowed = await search_queries.readable(db, access, [item.id for item, _ in ranked])
    visible = [(item, score) for item, score in ranked if item.id in allowed]
    top, nested = split_branches(visible, body.include_branches)
    page = top[body.offset: body.offset + body.max_results]
    recheck_ms = round((time.monotonic() - start) * 1000, 2)

    budget = TokenBudget.for_options(body.mode, body.max_response_tokens)
    now = datetime.now(UTC)
    results, context, used_tokens, weight_stubs = [], [], 0, 0

    def entry(item, score, full: bool) -> dict:
        node = allowed[item.id]
        signals, top_signal = _signals(trace, item.id)
        contributions = {name: value["contribution"] for name, value in signals.items()}
        return {
            "id": str(node.id), "scope": node.scope, "scope_id": node.scope_id,
            "owner_id": access.visible_identity(node.owner_id), "stub": node.stub,
            "content": item.content if full else None, "delivery": "full" if full else "stub",
            "content_truncated": bool(getattr(item, "content_truncated", False)) if full else False,
            "weight": node.weight, "version": node.version, "branch_type": node.branch_type,
            "relevant_until": node.relevant_until,
            "temporal_status": "expired" if node.relevant_until and node.relevant_until <= now else "current",
            "historical": not node.is_current,
            "scores": {"vector": contributions.get("query"), "text": contributions.get("keyword"),
                       "focus": contributions.get("focus"), "rrf": trace.scores.get(item.id),
                       "rerank": None, "relevance": round(float(score), 6), "weight": node.weight},
            "signals": signals, "top_signal": top_signal,
            "reranked": trace.reranked and "query" in signals,
        }

    for position, (item, score) in enumerate(page, start=body.offset + 1):
        branches = nested.get(str(item.id), [])
        is_stub = not isinstance(item, MemoryNodeRead)
        weight_stubs += is_stub and body.mode != "index"
        full_cost = _tokens(item) + sum(_tokens(b) for b, _ in branches)
        stub_cost = max(1, len(item.stub or "") // 4)
        full = budget.place(full_cost, stub_cost, is_stub=is_stub)
        row = entry(item, score, full)
        row["rank"] = position
        row["downgraded"] = not is_stub and not full
        row["tokens"] = full_cost if full else stub_cost
        row["branches"] = [
            entry(branch, branch_score, full and isinstance(branch, MemoryNodeRead))
            for branch, branch_score in branches
        ]
        used_tokens += row["tokens"]
        context.append(row["content"] if full else allowed[item.id].stub)
        results.append(row)

    full_count = sum(r["delivery"] == "full" for r in results)
    retrieved = len(outcome.results)
    funnel = [
        {"key": "matched", "label": "Candidates considered", "count": trace.pool},
        {"key": "filters", "label": "Ranked after retrieval unit and chunk expansion", "count": len(trace.order),
         "dropped": max(0, trace.pool - len(trace.order))},
        {"key": "limit", "label": "Within the 200-result retrieval cap", "count": retrieved,
         "dropped": max(0, len(trace.order) - retrieved)},
        {"key": "rbac", "label": "Readable on recheck", "count": len(visible),
         "dropped": retrieved - len(visible)},
        {"key": "page", "label": "On this page (branches nested or dropped, offset skipped)",
         "count": len(page), "dropped": len(visible) - len(page)},
        {"key": "weight", "label": "Below weight threshold (stub)", "count": len(page),
         "downgraded": weight_stubs},
        {"key": "budget", "label": "Within max_response_tokens", "count": len(page),
         "downgraded": budget.degraded},
    ]
    returned = {r["id"]: r for r in results}
    explain = await _explain(db, access, body, trace, returned, allowed, top, nested)
    next_offset = body.offset + len(page)
    has_more = bool(page) and next_offset < MAX_RESULTS and next_offset < len(top)
    response = {
        "run_as": access.principal.username,
        "retrieval": "vector" if outcome.retrieval == "vector" else "text",
        "fallback_reason": outcome.fallback_reason,
        "rerank": _rerank_status(body, reranker, trace, outcome.retrieval),
        "reranker_fallback_reason": outcome.reranker_fallback_reason,
        "ranking_path": trace.path,
        "weights": {name: round(value, 4) for name, value in trace.weights.items() if value},
        "disabled_signals": outcome.disabled_signals,
        "pivot": ({"suggested": outcome.pivot_suggested, "reason": outcome.pivot_reason}
                  if outcome.focused else None),
        "graph_neighbors_added": outcome.graph_neighbors_added,
        "graph_fallback_reason": outcome.graph_fallback_reason,
        "stages": [
            {"name": "Core search", "ms": retrieval_ms,
             "detail": "Shared search_memory pipeline with the person's grants applied in SQL"},
            {"name": "Recheck", "ms": recheck_ms, "detail": "Every returned row re-authorized before delivery"},
        ],
        "total_ms": round(retrieval_ms + recheck_ms, 2),
        "total_matching": outcome.total_matching,
        "offset": body.offset,
        "has_more": has_more,
        "next_offset": next_offset if has_more else None,
        "candidates": trace.pool, "omitted_count": max(0, len(top) - body.offset - len(page)),
        "weight_filtered": weight_stubs, "returned": len(results), "full_count": full_count,
        "stub_count": len(results) - full_count, "tokens": used_tokens,
        "results": results, "assembled_context": "\n\n".join(c for c in context if c),
        "funnel": funnel, "explain": explain,
        "snippet": search_snippets(body.query, _snippet_options(body, options)),
    }
    await retrieval_ops.record_search_sample(
        db, access, trace=trace, outcome=outcome, source="playground",
        returned=len(results), total_ms=response["total_ms"], rerank=response["rerank"],
        cuts={step["key"]: int(step.get("dropped", 0)) for step in funnel},
        tokens=used_tokens, recheck_ms=recheck_ms,
    )
    return response


async def _explain(db, access, body, trace: SearchTrace, returned, allowed, top, nested) -> list[dict]:
    """Where each asked-for memory landed, without revealing memories the person cannot read."""
    if not body.explain:
        return []
    order = {memory_id: index for index, memory_id in enumerate(trace.order)}
    candidates = [uid for uid in body.explain if uid in order or uid in trace.ranks]
    readable = await search_queries.readable(db, access, [uid for uid in candidates if uid not in allowed])
    readable.update({uid: node for uid, node in allowed.items() if uid in candidates})
    top_ids = [item.id for item, _ in top]
    nested_ids = {item.id for branches in nested.values() for item, _ in branches}
    out = []
    for uid in body.explain:
        key = str(uid)
        if key in returned:
            row = returned[key]
            out.append({"id": key, "found": True, "stage": "returned", "rank": row["rank"],
                        "detail": f"Returned at rank {row['rank']}"
                                  + (f", ranked mainly by {row['top_signal']}" if row["top_signal"] else ""),
                        "stub": row["stub"], "scope": row["scope"], "weight": row["weight"],
                        "signals": row["signals"]})
            continue
        if uid not in readable:
            out.append({"id": key, "found": False, "stage": "missing",
                        "detail": "Not among the candidates you can read for this query"})
            continue
        signals, top_signal = _signals(trace, uid)
        base = {"id": key, "found": False, "stub": readable[uid].stub, "scope": readable[uid].scope,
                "weight": readable[uid].weight, "signals": signals}
        if uid in nested_ids:
            out.append({**base, "stage": "branch", "detail": "Nested under its parent"})
        elif uid in allowed and uid not in top_ids:
            out.append({**base, "stage": "branch_dropped",
                        "detail": "A branch of a returned parent; set include_branches to nest it"})
        elif uid in top_ids:
            position = top_ids.index(uid) + 1
            stage = "before_offset" if position <= body.offset else "after_page"
            out.append({**base, "stage": stage, "rank": position,
                        "detail": f"Ranked {position}, outside offset {body.offset} and page size "
                                  f"{body.max_results}"})
        elif uid in order:
            position = order[uid] + 1
            out.append({**base, "stage": "below_limit", "rank": position,
                        "detail": f"Ranked {position}; retrieval keeps the top {trace.limit}"})
        else:
            out.append({**base, "stage": "filtered", "detail": "A candidate removed by the retrieval unit "
                                                               "or chunk expansion"})
    return out


_health_cache: dict[tuple[str, str], tuple[float, dict]] = {}


async def _probe(call) -> dict:
    start = time.monotonic()
    try:
        await asyncio.wait_for(call(), timeout=HEALTH_TIMEOUT_SECONDS)
    except Exception as exc:  # noqa: BLE001
        return {"configured": True, "available": False, "error": type(exc).__name__,
                "latency_ms": round((time.monotonic() - start) * 1000, 1)}
    return {"configured": True, "available": True, "error": None,
            "latency_ms": round((time.monotonic() - start) * 1000, 1)}


@router.get("/api/search/health")
async def search_health(access: AccessDep, settings: SettingsDep, embedding: SearchEmbeddingDep,
                        reranker: SearchRerankerDep, db: DbDep,
                        days: int | None = Query(default=None, ge=1, le=30)):
    """Embedding/reranker probe or historical metrics for the authorized principal."""
    if days is not None:
        return await retrieval_queries.search_health(db, access, days=days)
    del access  # Authentication only; the probe reveals no memory data.
    key = (settings.embedding_url, settings.reranker_url)
    cached = _health_cache.get(key)
    if cached and time.monotonic() - cached[0] < HEALTH_TTL_SECONDS:
        return cached[1]
    unconfigured = {"configured": False, "available": False, "error": None, "latency_ms": None}
    emb = (await _probe(lambda: embedding.embed("health check"))
           if settings.embedding_url else unconfigured)
    rer = (await _probe(lambda: reranker.rerank("health check", ["health check"]))
           if reranker is not None else unconfigured)
    report = {
        "embedding": emb,
        "reranker": rer,
        "retrieval": "vector" if emb["available"] else "text",
        "rerank": "on" if rer["available"] else "unavailable" if rer["configured"] else "not_configured",
        "fallback": (None if emb["available"] else
                     "Embeddings are unavailable: search ranks by full-text match under the same filters"),
        "checked_at": datetime.now(UTC),
    }
    _health_cache[key] = (time.monotonic(), report)
    return report
