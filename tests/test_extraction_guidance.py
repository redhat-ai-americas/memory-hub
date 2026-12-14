"""Contract checks for the canonical extraction guidance and its consumers."""

from pathlib import Path

ROOT = Path(__file__).parents[1]
GUIDANCE = ROOT / "prompts/extraction-guidelines.md"
GUIDANCE_VERSION = "version 1.0"


def test_guidance_declares_version_and_required_sections():
    text = GUIDANCE.read_text()

    assert "Version: 1.0" in text
    for section in (
        "## Extract",
        "## Skip",
        "## Scope",
        "## Weight",
        "## Content types",
        "## Applying the guidance by surface",
        "**Direct writes:**",
        "**Conversation extraction:**",
        "**Trace extraction:**",
        "**Promotion:**",
    ):
        assert section in text


def test_prompt_consumers_reference_the_guidance_version():
    consumers = (
        ROOT / "prompts/conversation_extraction.yaml",
        ROOT / "prompts/entity_extraction.yaml",
        ROOT / "prompts/fact_extraction.yaml",
        ROOT / "memory-hub-mcp/src/tools/write_memory.py",
        ROOT / "memory-hub-mcp/src/tools/memory.py",
        ROOT / "memory-hub-mcp/src/tools/update_memory.py",
        ROOT / "memory-hub-mcp/SYSTEM_PROMPT.md",
        ROOT / "memoryhub-cli/src/memoryhub_cli/project_config.py",
        ROOT / "memoryhub-local/src/memoryhub_local/services/extraction.py",
        ROOT / "memoryhub-local/src/memoryhub_local/tools/memory.py",
        ROOT / "sdk/src/memoryhub/extraction/base.py",
        ROOT / "sdk/README.md",
    )

    for consumer in consumers:
        text = consumer.read_text()
        assert "prompts/extraction-guidelines.md" in text, consumer
        assert GUIDANCE_VERSION in text, consumer


def test_guidance_keeps_safety_and_non_invention_contracts():
    text = GUIDANCE.read_text().lower()

    for required in ("credentials", "api keys", "unsupported inferences", "do not invent"):
        assert required in text
