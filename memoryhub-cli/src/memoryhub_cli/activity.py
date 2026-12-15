"""Local activity tracking for Claude Code and Codex lifecycle hooks.

Tracks write/update counts and turns since last write per session using a
small JSON file. Never persists prompt text, memory content, or search queries.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

_DEFAULT_STATE_DIR = (
    Path.home() / ".config" / "memoryhub" / "activity" / "sessions"
)
_EVENT_ALIASES = {
    "session-start": "session_start",
    "session_start": "session_start",
    "user-prompt-submit": "user_prompt_submit",
    "userpromptsubmit": "user_prompt_submit",
    "post-tool-use": "post_tool_use",
    "posttooluse": "post_tool_use",
    "cli-search": "cli_search",
    "cli-write": "cli_write",
    "session-end": "session_end",
    "sessionend": "session_end",
}
_MUTATING_ACTIONS = {"write", "update"}
_FAILURE_STATUSES = {"error", "failed", "failure", "rejected", "denied"}
_GATED_STATUSES = {"duplicate", "gated", "skipped"}
_NO_WRITE_REMINDER_INTERVAL = 10


def _stable_key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


def _state_path(state_dir: Path, session_key: str) -> Path:
    return state_dir / f"{session_key}.json"


def _load_state(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text())
        except (json.JSONDecodeError, ValueError, OSError):
            pass
    return {"turns_since_write": 0}


def _save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
    path.write_text(json.dumps(state))
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _tool_operation(payload: dict[str, Any]) -> str | None:
    """Return the MemoryHub mutating operation from a host tool event, or None."""
    name = str(payload.get("tool_name") or payload.get("toolName") or "")
    leaf = name.rsplit("__", 1)[-1].lower().replace("-", "_")
    tool_input = payload.get("tool_input") or payload.get("toolInput") or {}
    if not isinstance(tool_input, dict):
        tool_input = {}

    if leaf == "memory":
        action = str(tool_input.get("action") or "").lower()
    else:
        action = ""
        for suffix, operation in (
            ("write_memory", "write"),
            ("memoryhub_write", "write"),
            ("update_memory", "update"),
            ("memoryhub_update", "update"),
        ):
            if leaf == suffix:
                action = operation
                break

    return action if action in _MUTATING_ACTIONS else None


def _has_error(value: Any, _depth: int = 0) -> bool:
    """Return True when value contains a structured MCP error envelope."""
    if _depth > 10:
        return False
    if isinstance(value, dict):
        if value.get("isError") is True or value.get("is_error") is True:
            return True
        if value.get("success") is False or value.get("ok") is False:
            return True
        status = str(value.get("status", "")).lower()
        if status in _FAILURE_STATUSES | _GATED_STATUSES:
            return True
        curation = value.get("curation")
        if (
            isinstance(curation, dict)
            and curation.get("gated") is True
            and value.get("memory") is None
        ):
            return True
        for child in value.values():
            if _has_error(child, _depth + 1):
                return True
    elif isinstance(value, list):
        for item in value:
            if _has_error(item, _depth + 1):
                return True
    return False


def _tool_succeeded(payload: dict[str, Any]) -> bool:
    """Return True when the tool response contains no structured error envelope."""
    response = payload.get("tool_response", payload.get("toolResponse"))
    if response is None:
        return False
    return not _has_error(response)


def process_activity_hook(
    event: str,
    payload: dict[str, Any],
    *,
    state_dir: Path | None = None,
    _config: dict | None = None,
) -> str | None:
    """Record one host hook event and return context to inject, when useful."""
    if _config is None:
        from memoryhub_cli.config import load_config  # noqa: PLC0415
        _config = load_config()
    if not _config.get("activity_reporting", True):
        return None

    normalized = _EVENT_ALIASES.get(event.lower().replace("-", "_"))
    if normalized is None:
        normalized = _EVENT_ALIASES.get(event.lower())
    if normalized is None:
        return None

    session_id = payload.get("session_id") or payload.get("sessionId")
    if not isinstance(session_id, str) or not session_id:
        return None
    project_dir = str(payload.get("cwd") or os.getcwd())
    project_key = _stable_key(os.path.realpath(project_dir))
    session_key = _stable_key(f"{project_key}:{session_id}")

    _state_dir = state_dir or _DEFAULT_STATE_DIR
    path = _state_path(_state_dir, session_key)
    state = _load_state(path)

    if normalized == "post_tool_use":
        operation = _tool_operation(payload)
        if operation is None or not _tool_succeeded(payload):
            return None
        state["turns_since_write"] = 0
        _save_state(path, state)
        return "Saved 1 memory." if operation == "write" else "Updated 1 memory."

    if normalized == "user_prompt_submit":
        turns = state.get("turns_since_write", 0) + 1
        state["turns_since_write"] = turns
        _save_state(path, state)
        if turns >= _NO_WRITE_REMINDER_INTERVAL and turns % _NO_WRITE_REMINDER_INTERVAL == 0:
            return (
                f"No successful memory write in {turns} user turns. If the current "
                "work contains durable information, consider saving it; "
                "do not create low-value memories just to satisfy this reminder."
            )
        return None

    if normalized == "cli_write":
        count = payload.get("count", 0)
        try:
            if int(count) > 0:
                state["turns_since_write"] = 0
                _save_state(path, state)
        except (TypeError, ValueError):
            pass
        return None

    # session_start, session_end, cli_search: no-op
    return None


def format_hook_output(event_name: str, context: str) -> str:
    """Return the shared JSON envelope accepted by Claude Code and Codex."""
    safe_event = re.sub(r"[^A-Za-z]", "", event_name)
    return json.dumps({
        "hookSpecificOutput": {
            "hookEventName": safe_event,
            "additionalContext": context,
        }
    })


__all__ = ["format_hook_output", "process_activity_hook"]
