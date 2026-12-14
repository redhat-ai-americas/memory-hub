"""A rule preview must agree with the inline write-time regex scanner."""

import pytest

from memoryhub_core.services.curation.pipeline import _apply_regex_rule
from memoryhub_core.services.curation.preview import preview_content_rule


@pytest.mark.parametrize(
    ("sample", "pattern_set", "pattern"),
    [
        ("Contact alice@example.com", "pii", None),
        ("Nothing sensitive here", "pii", None),
        ("The launch code is ALPHA-123", None, r"ALPHA-\d+"),
        ("Nothing sensitive here", None, r"ALPHA-\d+"),
    ],
)
def test_draft_uses_the_same_scanner_as_a_write(sample, pattern_set, pattern):
    config = {"pattern_set": pattern_set} if pattern_set else {"pattern": pattern}
    rule = type("Rule", (), {"name": "draft", "action": "block"})()
    write_match = _apply_regex_rule(rule, sample, pattern_set, config, [])
    preview = preview_content_rule(
        sample=sample, tier="regex", action="block", pattern=pattern,
        pattern_set=pattern_set,
    )
    assert preview["matched"] is (write_match is not None)
    assert bool(preview["matches"]) is preview["matched"]


def test_embedding_preview_refuses_to_claim_a_reference_matches_the_write_pipeline():
    with pytest.raises(ValueError, match="Only regex"):
        preview_content_rule(sample="sample", tier="embedding", action="flag")


def test_invalid_pattern_is_rejected():
    with pytest.raises(ValueError, match="Invalid regular expression"):
        preview_content_rule(sample="sample", tier="regex", action="block", pattern="(")


def test_unimplemented_action_is_not_presented_as_effective():
    with pytest.raises(ValueError, match="not applied"):
        preview_content_rule(sample="sample", tier="regex", action="merge", pattern="sample")
