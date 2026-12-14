"""The ranked search pipeline shared by the MCP ``search_memory`` tool and the dashboard.

``run_search`` takes the caller's options and already-resolved visibility
grants and runs the same retrieval, ranking, counting and boosts for every
transport, so an option changes results the same way everywhere. Transports
keep only what is theirs: how grants are resolved (agent claims or human
memberships), result formatting, and the MCP cache-stable ordering.

Shared post-processing helpers live here too: domain boost, index mode,
branch nesting and the token-budget rule that degrades results to stubs.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.exceptions import (
    EmbeddingContentTooLargeError,
    EmbeddingServiceError,
    EmbeddingServiceUnavailableError,
    ProjectNotFoundError,
)
from memoryhub_core.models.schemas import MemoryNodeRead, MemoryNodeStub, MemoryScope
from memoryhub_core.queries import search as search_queries
from memoryhub_core.services.memory import (
    _build_search_filters,
    _bulk_branch_flags,
    count_search_matches,
    node_to_read,
    search_memories,
    search_memories_with_focus,
)
from memoryhub_core.services.pattern import PatternSignal, detect_patterns
from memoryhub_core.services.search_trace import SearchTrace

logger = logging.getLogger(__name__)

VALID_SCOPES = frozenset(s.value for s in MemoryScope)
SIGNAL_NAMES = frozenset({"reranker", "focus", "keyword", "domain", "graph"})
RETRIEVAL_UNITS = frozenset({"facts", "chunks", "parents", "auto"})
TEMPORAL_STATUSES = frozenset({"current", "expired", "expiring_soon", "all"})
MODES = frozenset({"full", "index", "full_only"})
MAX_RESULTS = 200
DOMAIN_BOOST_PER_MATCH = 0.15  # 15% score boost per matching domain
DOMAIN_BOOST_CAP = 0.30  # max 30% total boost

Result = tuple[MemoryNodeRead | MemoryNodeStub, float]


@dataclass(frozen=True)
class SearchGrants:
    """What the caller may see, resolved by the transport before searching.

    ``authorized_scopes`` maps a scope to the owners allowed in it (None:
    any owner); an empty dict means the caller sees nothing.
    """

    tenant_id: str
    authorized_scopes: dict[str, Any] | None
    project_ids: set[str] | None = None
    campaign_ids: set[str] | None = None
    role_names: set[str] | None = None


@dataclass
class SearchOptions:
    query: str
    scope: str | None = None
    owner_id: str | None = None
    max_results: int = 10
    weight_threshold: float = 0.0
    current_only: bool = True
    mode: str = "full"
    focus: str | None = None
    session_focus_weight: float = 0.4
    domains: list[str] | None = None
    domain_boost_weight: float = 0.3
    graph_depth: int = 0
    graph_relationship_types: list[str] | None = None
    graph_boost_weight: float = 0.2
    entities: list[str] | None = None
    return_chunks: bool = False
    retrieval_unit: str | None = None
    content_type: str | None = None
    source: str | None = None
    exclude_source: str | None = None
    temporal_status: str | None = None
    disabled_signals: list[str] | None = None

    def validate(self) -> SearchOptions:
        if not self.query.strip():
            raise ValueError("Query cannot be empty")
        if self.scope is not None and self.scope not in VALID_SCOPES:
            raise ValueError(f"Invalid scope filter: {self.scope!r}")
        if self.mode not in MODES:
            raise ValueError(f"Invalid mode: {self.mode!r}")
        if self.retrieval_unit is not None and self.retrieval_unit not in RETRIEVAL_UNITS:
            raise ValueError(f"Invalid retrieval_unit: {self.retrieval_unit!r}")
        if self.temporal_status is not None and self.temporal_status not in TEMPORAL_STATUSES:
            raise ValueError(f"Invalid temporal_status: {self.temporal_status!r}")
        unknown = set(self.disabled_signals or ()) - SIGNAL_NAMES
        if unknown:
            raise ValueError(f"Unknown signals: {sorted(unknown)}")
        if not 1 <= self.max_results <= MAX_RESULTS:
            raise ValueError(f"max_results must be between 1 and {MAX_RESULTS}")
        if not 0 <= self.graph_depth <= 3:
            raise ValueError("graph_depth must be between 0 and 3")
        return self

    @property
    def focused(self) -> bool:
        return bool(self.focus and self.focus.strip())

    @property
    def effective_weight_threshold(self) -> float:
        # mode="full_only" never stubs.
        return 0.0 if self.mode == "full_only" else self.weight_threshold


@dataclass
class SearchBackend:
    """The retrieval functions ``run_search`` calls, injectable for transports and tests."""

    search: Callable[..., Awaitable[list[Result]]] = search_memories
    search_with_focus: Callable[..., Awaitable[Any]] = search_memories_with_focus
    count: Callable[..., Awaitable[int]] = count_search_matches
    detect_patterns: Callable[..., Awaitable[list[PatternSignal]]] = detect_patterns


@dataclass
class SearchOutcome:
    results: list[Result]
    total_matching: int
    focused: bool = False
    pivot_suggested: bool = False
    pivot_distance: float | None = None
    pivot_threshold: float | None = None
    pivot_reason: str | None = None
    used_reranker: bool = False
    reranker_fallback_reason: str | None = None
    keyword_matches: int = 0
    disabled_signals: list[str] = field(default_factory=list)
    graph_neighbors_added: int = 0
    graph_fallback_reason: str | None = None
    pattern_signals: list[PatternSignal] = field(default_factory=list)
    retrieval: str = "vector"  # "vector", or "keyword" after a visible fallback
    fallback_reason: str | None = None


async def run_search(
    session: AsyncSession,
    embedding_service: Any,
    options: SearchOptions,
    grants: SearchGrants,
    *,
    reranker: Any = None,
    backend: SearchBackend | None = None,
    trace: SearchTrace | None = None,
    detect_owner_patterns: bool = True,
    keyword_fallback: bool = False,
) -> SearchOutcome:
    """Retrieve, rank and count one search.

    The focused path (when ``focus`` is set) blends query, focus, domain,
    graph and keyword ranks with RRF in the service; the plain path blends
    query and keyword ranks and then applies the post-retrieval domain boost.
    ``total_matching`` counts every memory under the same filter set,
    independent of ``max_results``.

    With ``keyword_fallback``, an embedding service that is unreachable,
    times out or answers with an error does not fail the search: results
    come from full-text ranking under the same filters, and the outcome says
    so (``retrieval="keyword"`` and ``fallback_reason``).
    Without it the error propagates, as agents expect.
    """
    backend = backend or SearchBackend()
    disabled = set(options.disabled_signals) if options.disabled_signals else None
    common = dict(
        tenant_id=grants.tenant_id,
        scope=options.scope,
        owner_id=options.owner_id,
        weight_threshold=options.effective_weight_threshold,
        max_results=options.max_results,
        current_only=options.current_only,
        authorized_scopes=grants.authorized_scopes,
        campaign_ids=grants.campaign_ids,
        project_ids=grants.project_ids,
        role_names=grants.role_names,
        entity_names=options.entities,
        content_type=options.content_type,
        temporal_status=options.temporal_status,
        disabled_signals=disabled,
        reranker=reranker,
        return_chunks=options.return_chunks,
        retrieval_unit=options.retrieval_unit,
        source=options.source,
        exclude_source=options.exclude_source,
    )
    if trace is not None:
        common["trace"] = trace
    outcome = SearchOutcome(results=[], total_matching=0, focused=options.focused)
    started = time.perf_counter()
    try:
        await _retrieve(session, embedding_service, options, backend, common, outcome, grants,
                        detect_owner_patterns)
    except EmbeddingContentTooLargeError:
        raise
    except EmbeddingServiceError as exc:
        # Unreachable, timed out or answering with an error: the query itself is fine.
        if not keyword_fallback:
            raise
        outcome.focused = False
        reason = exc.reason if isinstance(exc, EmbeddingServiceUnavailableError) else str(exc)
        outcome.retrieval, outcome.fallback_reason = "keyword", f"embedding service unavailable: {reason}"
        outcome.results, outcome.total_matching = await keyword_search(session, options, grants, trace=trace)
    if trace is not None:
        trace.stage_ms["retrieval"] = round((time.perf_counter() - started) * 1000, 3)
    if outcome.retrieval != "keyword":
        started = time.perf_counter()
        outcome.total_matching = await backend.count(
            session=session,
            tenant_id=grants.tenant_id,
            scope=options.scope,
            owner_id=options.owner_id,
            current_only=options.current_only,
            authorized_scopes=grants.authorized_scopes,
            campaign_ids=grants.campaign_ids,
            project_ids=grants.project_ids,
            role_names=grants.role_names,
            entity_names=options.entities,
            content_type=options.content_type,
            temporal_status=options.temporal_status,
            source=options.source,
            exclude_source=options.exclude_source,
        )
        if trace is not None:
            trace.stage_ms["count"] = round((time.perf_counter() - started) * 1000, 3)
    # The focused path ranks domains inside the RRF blend; boosting again
    # here would count them twice.
    if options.domains and outcome.results and not outcome.focused:
        started = time.perf_counter()
        outcome.results = apply_domain_boost(outcome.results, options.domains)
        if trace is not None:
            trace.stage_ms["domain_boost"] = round((time.perf_counter() - started) * 1000, 3)
    return outcome


async def _retrieve(session, embedding_service, options, backend, common, outcome, grants, detect_owner_patterns):
    disabled = common["disabled_signals"]
    if options.focused:
        bundle = await backend.search_with_focus(
            query=options.query, session=session, embedding_service=embedding_service,
            focus_string=options.focus.strip(), session_focus_weight=options.session_focus_weight,
            domains=options.domains, domain_boost_weight=options.domain_boost_weight,
            graph_depth=options.graph_depth, graph_relationship_types=options.graph_relationship_types,
            graph_boost_weight=options.graph_boost_weight, **common,
        )
        outcome.results = bundle.results
        outcome.pivot_suggested = bundle.pivot_suggested
        outcome.pivot_distance = bundle.pivot_distance
        outcome.pivot_threshold = bundle.pivot_threshold
        outcome.pivot_reason = bundle.pivot_reason
        outcome.used_reranker = bundle.used_reranker
        outcome.reranker_fallback_reason = bundle.fallback_reason
        outcome.keyword_matches = bundle.keyword_matches
        outcome.disabled_signals = sorted(bundle.disabled_signals) if bundle.disabled_signals else []
        outcome.graph_neighbors_added = bundle.graph_neighbors_added
        outcome.graph_fallback_reason = bundle.graph_fallback_reason
        outcome.pattern_signals = bundle.pattern_signals
    else:
        outcome.results = await backend.search(
            query=options.query, session=session, embedding_service=embedding_service, **common,
        )
        outcome.disabled_signals = sorted(disabled) if disabled else []
        # Within-owner topic clusters; best effort, as in search_memory.
        if detect_owner_patterns and options.owner_id:
            try:
                query_embedding = await embedding_service.embed(options.query)
                outcome.pattern_signals = await backend.detect_patterns(
                    query_embedding, session, owner_id=options.owner_id, tenant_id=grants.tenant_id,
                )
            except Exception:  # noqa: BLE001
                logger.exception(
                    "Owner pattern detection failed for tenant %s and owner %s",
                    grants.tenant_id, options.owner_id,
                )


async def human_search_grants(db: AsyncSession, access: Access, project: str | None = None) -> SearchGrants:
    """Grants from a dashboard person's direct memberships; agent token scopes never count.

    With ``project`` (the agent's ``project_id``), project memories are
    limited to that project and campaign memories to campaigns it is
    enrolled in, as in ``search_memory``. Other scopes are unchanged. A
    project the caller cannot search raises ``ProjectNotFoundError``.
    """
    scopes, projects, roles, campaigns = access.search_grants()
    scopes = dict(scopes)
    if project is not None:
        if project not in projects:
            raise ProjectNotFoundError(project)
        projects = {project}
        scopes["project"] = [project]
        campaigns = set(campaigns) & await search_queries.project_campaigns(db, access.principal.tenant_id, project)
        if not campaigns:
            scopes.pop("campaign", None)
    return SearchGrants(
        tenant_id=access.principal.tenant_id,
        authorized_scopes=scopes,
        project_ids=set(projects),
        campaign_ids=set(campaigns),
        role_names=set(roles),
    )


async def keyword_search(
    session: AsyncSession, options: SearchOptions, grants: SearchGrants, *, trace: SearchTrace | None = None,
) -> tuple[list[Result], int]:
    """Full-text ranking under the same filters, for when embeddings are unavailable."""
    filters = _build_search_filters(
        options.scope, options.owner_id, options.current_only, grants.authorized_scopes, grants.tenant_id,
        campaign_ids=grants.campaign_ids, project_ids=grants.project_ids, role_names=grants.role_names,
        entity_names=options.entities, content_type=options.content_type,
        temporal_status=options.temporal_status, source=options.source, exclude_source=options.exclude_source,
    )
    if filters is None:
        return [], 0
    matching = await search_queries.keyword_count(session, options.query, filters)
    rows = await search_queries.keyword_rows(session, options.query, filters, options.max_results)
    if trace is not None:
        trace.path, trace.pool, trace.keyword_hits = "keyword", matching, matching
        trace.record_order([(node, score) for node, score in rows], options.max_results)
    flags = await _bulk_branch_flags([node.id for node, _ in rows], session)
    threshold = options.effective_weight_threshold
    results: list[Result] = []
    for node, score in rows:
        has_children, has_rationale, branch_count = flags.get(node.id, (False, False, 0))
        read = node_to_read(node, has_children=has_children, has_rationale=has_rationale, branch_count=branch_count)
        results.append((read if node.weight >= threshold else to_stub(read), float(score)))
    return results, matching


def apply_domain_boost(results: list[Result], query_domains: list[str]) -> list[Result]:
    """Boost results whose domain tags overlap the query domains; never a filter."""
    query_set = {d.lower() for d in query_domains}
    boosted = []
    for item, score in results:
        item_domains = {d.lower() for d in (getattr(item, "domains", None) or [])}
        overlap = len(item_domains & query_set)
        if overlap > 0:
            boost = min(overlap * DOMAIN_BOOST_PER_MATCH, DOMAIN_BOOST_CAP)
            score = min(1.0, score * (1.0 + boost))
        boosted.append((item, score))
    boosted.sort(key=lambda x: x[1], reverse=True)
    return boosted


def to_stub(read: MemoryNodeRead) -> MemoryNodeStub:
    """Project a full result to its stub, keeping parent, type and source.

    content_type and source must be carried over: the schema defaults would
    otherwise relabel every degraded result (#552 follow-up).
    """
    return MemoryNodeStub(
        id=read.id,
        parent_id=read.parent_id,
        stub=read.stub,
        scope=read.scope,
        weight=read.weight,
        branch_type=read.branch_type,
        has_children=read.has_children,
        has_rationale=read.has_rationale,
        domains=read.domains,
        content_type=read.content_type,
        source=read.source,
        created_at=read.created_at,
    )


def apply_index_mode(results: list[Result], mode: str) -> list[Result]:
    """mode="index" returns every result as a stub."""
    if mode != "index":
        return results
    return [((to_stub(item) if isinstance(item, MemoryNodeRead) else item), score) for item, score in results]


def split_branches(results: list[Result], include_branches: bool) -> tuple[list[Result], dict[str, list[Result]]]:
    """Separate branches whose parent is also a result.

    Such branches are dropped, or nested under the parent when
    ``include_branches`` is set; the parent's has_rationale/has_children
    flags tell the reader there is more. Other results stay top level.
    """
    ids = {str(item.id) for item, _ in results}
    top_level: list[Result] = []
    nested: dict[str, list[Result]] = {}
    for item, score in results:
        parent_id = getattr(item, "parent_id", None)
        if parent_id is not None and str(parent_id) in ids:
            if include_branches:
                nested.setdefault(str(parent_id), []).append((item, score))
        else:
            top_level.append((item, score))
    return top_level, nested


@dataclass
class TokenBudget:
    """The soft response cap of search_memory.

    Results are walked in order. The first full result that does not fit,
    and every full result after it, is delivered as a stub. Stubs are always
    delivered so no match is silently lost. ``mode="full_only"`` and a cap of
    0 disable the budget.
    """

    remaining: int
    disabled: bool = False
    exhausted: bool = False
    degraded: int = 0

    @classmethod
    def for_options(cls, mode: str, max_response_tokens: int) -> TokenBudget:
        return cls(remaining=max_response_tokens, disabled=mode == "full_only" or max_response_tokens == 0)

    def place(self, full_cost: int, stub_cost: int, *, is_stub: bool) -> bool:
        """Return True to deliver the full form, False for the stub."""
        if is_stub:
            self.remaining = max(0, self.remaining - stub_cost)
            return False
        if self.disabled:
            return True
        if not self.exhausted and full_cost <= self.remaining:
            self.remaining -= full_cost
            return True
        self.exhausted = True
        self.degraded += 1
        self.remaining = max(0, self.remaining - stub_cost)
        return False
