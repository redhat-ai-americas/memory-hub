"""The MCP and SDK calls equivalent to a playground search.

Only options that differ from the tool defaults are written, in the order
the tool declares them. The playground ranks results by score, so the
snippets ask for ``raw_results=True``; agents get cache-stable ordering by
default. An unset owner means every owner the caller may read, which the
tool spells ``owner_id=""``.
"""

from __future__ import annotations

import json
from typing import Any

# (option, MCP default) in search_memory's declaration order.
_MCP_DEFAULTS: tuple[tuple[str, Any], ...] = (
    ("scope", None), ("owner_id", None), ("max_results", 10), ("weight_threshold", 0.0),
    ("current_only", True), ("mode", "full"), ("max_response_tokens", 4000), ("include_branches", False),
    ("focus", None), ("session_focus_weight", 0.4), ("domain_boost_weight", 0.3), ("project_id", None),
    ("domains", None), ("graph_depth", 0), ("graph_relationship_types", None), ("graph_boost_weight", 0.2),
    ("entities", None), ("return_chunks", False), ("retrieval_unit", None), ("raw_results", False),
    ("content_type", None), ("source", None), ("exclude_source", None), ("temporal_status", None),
    ("disabled_signals", None),
)
_SDK_OPTIONS = frozenset({
    "scope", "owner_id", "max_results", "weight_threshold", "current_only", "mode", "max_response_tokens",
    "include_branches", "focus", "session_focus_weight", "project_id", "domains", "domain_boost_weight",
    "raw_results", "content_type", "disabled_signals", "return_chunks", "retrieval_unit", "source",
    "exclude_source",
})


def _literal(value: Any) -> str:
    if isinstance(value, bool):
        return "True" if value else "False"
    if value is None:
        return "None"
    return json.dumps(value)


def search_snippets(query: str, options: dict[str, Any]) -> dict[str, Any]:
    values = {**options, "raw_results": True}
    if values.get("owner_id") is None:
        values["owner_id"] = ""
    chosen = []
    for name, default in _MCP_DEFAULTS:
        if name not in values:
            continue
        value = values[name]
        # The owner is always explicit: the tool otherwise defaults to the caller.
        if name == "owner_id" or (value != default and value != []):
            chosen.append((name, value))
    mcp_args = ", ".join([f"query={_literal(query)}", *(f"{name}={_literal(v)}" for name, v in chosen)])
    sdk = [(name, v) for name, v in chosen if name in _SDK_OPTIONS]
    sdk_args = ", ".join([_literal(query), *(f"{name}={_literal(v)}" for name, v in sdk)])
    return {
        "mcp": f"search_memory({mcp_args})",
        "sdk": f"await client.search({sdk_args})",
        "sdk_unsupported": [name for name, _ in chosen if name not in _SDK_OPTIONS],
    }
