"""Optional ranking trace filled by the Core search functions.

A caller that passes a ``SearchTrace`` to ``search_memories`` or
``search_memories_with_focus`` gets the per-candidate signal ranks, the RRF
weights and the ranked order before the ``max_results`` cut. Callers that
pass nothing pay nothing. The trace holds only candidates that already
passed the SQL visibility filters of the search.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

SIGNALS = ("query", "focus", "keyword", "domain", "graph")


@dataclass
class SearchTrace:
    path: str = "plain"  # "plain", "focus" or "weight_order" (no pgvector)
    k_recall: int = 0
    pool: int = 0
    keyword_hits: int = 0
    graph_neighbors: int = 0
    reranked: bool = False
    rrf_k: int = 0
    weights: dict[str, float] = field(default_factory=dict)
    ranks: dict[uuid.UUID, dict[str, int]] = field(default_factory=dict)
    scores: dict[uuid.UUID, float] = field(default_factory=dict)
    order: list[uuid.UUID] = field(default_factory=list)
    limit: int = 0
    stage_ms: dict[str, float] = field(default_factory=dict)

    def record_ranks(self, nodes, signals: dict[str, dict[uuid.UUID, int]], miss_rank: int) -> None:
        self.ranks = {
            node.id: {name: ranks.get(node.id, miss_rank) for name, ranks in signals.items()}
            for node in nodes
        }

    def record_order(self, scored, limit: int) -> None:
        self.order = [node.id for node, _score in scored]
        self.scores = {node.id: float(score) for node, score in scored}
        self.limit = limit

    def contributions(self, memory_id: uuid.UUID) -> dict[str, float] | None:
        """Each active signal's share of the RRF score, or None if not traced."""
        ranks = self.ranks.get(memory_id)
        if ranks is None:
            return None
        return {
            name: self.weights[name] / (self.rrf_k + rank)
            for name, rank in ranks.items()
            if self.weights.get(name)
        }
