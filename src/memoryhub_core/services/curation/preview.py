"""Preview a draft content rule using the scanners used by the write pipeline."""

import re

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.services.curation.scanner import scan_content, scan_with_custom_patterns
from memoryhub_core.services.curation.similarity import check_similarity
from memoryhub_core.services.embeddings import EmbeddingService


def embedding_rule_matches(score: float | None, threshold: float) -> bool:
    """Use the write path's cosine score for a draft and a persisted rule."""
    return score is not None and score >= threshold


async def preview_embedding_rule(
    *, sample: str, action: str, threshold: float, owner_id: str,
    scope: str, tenant_id: str, session: AsyncSession, embedding: EmbeddingService,
) -> dict:
    """Compare a sample with the same stored-memory pool used on writes."""
    if action not in {"block", "quarantine", "reject_with_pointer", "flag"}:
        raise ValueError("This action is not applied by the embedding write pipeline")
    if not 0.5 <= threshold <= 1:
        raise ValueError("Similarity threshold must be between 0.5 and 1")
    vector = await embedding.embed(sample)
    similar = await check_similarity(vector, owner_id, scope, session, tenant_id=tenant_id,
                                     flag_threshold=threshold, max_results=1)
    matched = embedding_rule_matches(similar.nearest_score, threshold)
    return {
        "matched": matched, "action": action, "score": similar.nearest_score,
        "threshold": threshold,
        "matches": ([{"name": "similar_memory", "detail": "A stored memory meets the threshold"}]
                    if matched else []),
    }


def preview_content_rule(
    *, sample: str, tier: str, action: str, pattern: str | None = None,
    pattern_set: str | None = None,
) -> dict:
    """Evaluate a regex draft without loading rules or writing a memory.

    The write pipeline calls the same scanners for its regex tier.
    """
    if tier != "regex":
        raise ValueError("Only regex rules can be tested on sample text")
    if action not in {"block", "quarantine", "reject_with_pointer", "flag"}:
        raise ValueError("This action is not applied by the regex write pipeline")
    if pattern_set:
        if pattern_set not in {"secrets", "pii"}:
            raise ValueError("Unknown built-in pattern set")
        matches = scan_content(sample, pattern_set=pattern_set)
    elif pattern:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError("Invalid regular expression") from exc
        matches = scan_with_custom_patterns(sample, {"draft": pattern})
    else:
        raise ValueError("A pattern or built-in pattern set is required")

    return {
        "matched": bool(matches),
        "action": action,
        "matches": [
            {"name": match.pattern_name, "detail": match.detail}
            for match in matches
        ],
    }
