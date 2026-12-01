"""Preview a draft content rule using the scanners used by the write pipeline."""

import re

from memoryhub_core.services.curation.scanner import scan_content, scan_with_custom_patterns


def preview_content_rule(
    *, sample: str, tier: str, action: str, pattern: str | None = None,
    pattern_set: str | None = None,
) -> dict:
    """Evaluate a regex draft without loading rules or writing a memory.

    The write pipeline calls the same scanners for its regex tier. A draft
    embedding rule cannot be previewed here: the write pipeline compares a
    memory to tenant-visible stored vectors, not to a supplied reference.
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
