"""Tests for client-side MemoryHub activity tracking."""

from __future__ import annotations

import json

from memoryhub_cli.activity import format_hook_output, process_activity_hook

_BASE_NS = 1_700_000_000_000_000_000
_NO_WRITE_CONFIG = {"activity_reporting": True}
_DISABLED_CONFIG = {"activity_reporting": False}


def _payload(session_id: str, cwd: str, **values):
    return {"session_id": session_id, "cwd": cwd, **values}


def test_post_tool_use_write_emits_confirmation(tmp_path):
    cwd = str(tmp_path / "project")
    session = "s1"

    result = process_activity_hook(
        "post-tool-use",
        _payload(
            session,
            cwd,
            tool_name="mcp__memoryhub__memory",
            tool_input={"action": "write", "content": "private memory text"},
            tool_response={"memory": {"id": "mem-1"}},
        ),
        state_dir=tmp_path,
        _config=_NO_WRITE_CONFIG,
    )
    assert result == "Saved 1 memory."


def test_post_tool_use_update_emits_confirmation(tmp_path):
    cwd = str(tmp_path / "project")

    result = process_activity_hook(
        "post-tool-use",
        _payload(
            "s1",
            cwd,
            tool_name="mcp__memoryhub__memory",
            tool_input={"action": "update"},
            tool_response={"memory": {"id": "mem-1"}},
        ),
        state_dir=tmp_path,
        _config=_NO_WRITE_CONFIG,
    )
    assert result == "Updated 1 memory."


def test_post_tool_use_failed_write_returns_none(tmp_path):
    cwd = str(tmp_path / "project")

    for response in (
        None,
        {"isError": True},
        {"success": False},
        {"status": "error"},
        {"memory": None, "curation": {"gated": True}},
    ):
        payload = _payload(
            "s1",
            cwd,
            tool_name="mcp__memoryhub__memory",
            tool_input={"action": "write"},
        )
        if response is not None:
            payload["tool_response"] = response
        result = process_activity_hook(
            "post-tool-use",
            payload,
            state_dir=tmp_path,
            _config=_NO_WRITE_CONFIG,
        )
        assert result is None, f"Expected None for response={response}"


def test_successful_write_resets_turn_counter_and_suppresses_reminder(tmp_path):
    cwd = str(tmp_path / "project")
    session = "s1"

    for turn in range(1, 11):
        process_activity_hook(
            "user-prompt-submit",
            _payload(session, cwd),
            state_dir=tmp_path,
            _config=_NO_WRITE_CONFIG,
        )

    # Trigger a successful write to reset the counter
    process_activity_hook(
        "post-tool-use",
        _payload(
            session,
            cwd,
            tool_name="mcp__memoryhub__memory",
            tool_input={"action": "write"},
            tool_response={"memory": {"id": "mem-1"}},
        ),
        state_dir=tmp_path,
        _config=_NO_WRITE_CONFIG,
    )

    # Next user-prompt-submit should not emit a reminder (counter reset to 1)
    result = process_activity_hook(
        "user-prompt-submit",
        _payload(session, cwd),
        state_dir=tmp_path,
        _config=_NO_WRITE_CONFIG,
    )
    assert result is None


def test_nudges_at_ten_turns_without_write(tmp_path):
    cwd = str(tmp_path / "project")
    session = "s1"

    result = None
    for turn in range(1, 11):
        result = process_activity_hook(
            "user-prompt-submit",
            _payload(session, cwd),
            state_dir=tmp_path,
            _config=_NO_WRITE_CONFIG,
        )
    assert result is not None
    assert "10 user turns" in result
    assert "No successful memory write" in result


def test_nudges_every_ten_turns(tmp_path):
    cwd = str(tmp_path / "project")
    session = "s1"

    for turn in range(1, 21):
        result = process_activity_hook(
            "user-prompt-submit",
            _payload(session, cwd),
            state_dir=tmp_path,
            _config=_NO_WRITE_CONFIG,
        )
    assert result is not None
    assert "20 user turns" in result


def test_no_reminder_before_ten_turns(tmp_path):
    cwd = str(tmp_path / "project")
    session = "s1"

    for turn in range(1, 9):
        result = process_activity_hook(
            "user-prompt-submit",
            _payload(session, cwd),
            state_dir=tmp_path,
            _config=_NO_WRITE_CONFIG,
        )
        assert result is None, f"Expected None at turn {turn}"


def test_cli_write_resets_turn_counter(tmp_path):
    cwd = str(tmp_path / "project")
    session = "s1"

    for _ in range(5):
        process_activity_hook(
            "user-prompt-submit",
            _payload(session, cwd),
            state_dir=tmp_path,
            _config=_NO_WRITE_CONFIG,
        )

    process_activity_hook(
        "cli-write",
        _payload(session, cwd, count=2),
        state_dir=tmp_path,
        _config=_NO_WRITE_CONFIG,
    )

    # Next 9 turns should produce no reminder (counter reset)
    for _ in range(9):
        result = process_activity_hook(
            "user-prompt-submit",
            _payload(session, cwd),
            state_dir=tmp_path,
            _config=_NO_WRITE_CONFIG,
        )
        assert result is None


def test_activity_reporting_disabled_returns_none(tmp_path):
    cwd = str(tmp_path / "project")
    session = "s1"

    for _ in range(10):
        result = process_activity_hook(
            "user-prompt-submit",
            _payload(session, cwd),
            state_dir=tmp_path,
            _config=_DISABLED_CONFIG,
        )
        assert result is None

    result = process_activity_hook(
        "post-tool-use",
        _payload(
            session,
            cwd,
            tool_name="mcp__memoryhub__memory",
            tool_input={"action": "write"},
            tool_response={"memory": {"id": "mem-1"}},
        ),
        state_dir=tmp_path,
        _config=_DISABLED_CONFIG,
    )
    assert result is None


def test_success_string_in_content_does_not_trigger_false_negative(tmp_path):
    """A memory whose content starts with 'Error' must still count as a successful write."""
    cwd = str(tmp_path / "project")
    session = "s1"

    result = process_activity_hook(
        "post-tool-use",
        _payload(
            session,
            cwd,
            tool_name="mcp__memoryhub__memory",
            tool_input={"action": "write"},
            tool_response={
                "memory": {
                    "id": "mem-1",
                    "content": "Error handling should use retries",
                }
            },
        ),
        state_dir=tmp_path,
        _config=_NO_WRITE_CONFIG,
    )
    assert result == "Saved 1 memory."


def test_state_not_persisted_to_sqlite(tmp_path):
    """State must be stored as JSON files, not SQLite."""
    cwd = str(tmp_path / "project")
    process_activity_hook(
        "post-tool-use",
        _payload(
            "s1",
            cwd,
            tool_name="mcp__memoryhub__memory",
            tool_input={"action": "write"},
            tool_response={"memory": {"id": "mem-1"}},
        ),
        state_dir=tmp_path,
        _config=_NO_WRITE_CONFIG,
    )
    db_files = list(tmp_path.glob("*.sqlite3")) + list(tmp_path.glob("*.db"))
    assert not db_files, "SQLite files should not be created"


def test_formats_host_hook_context_as_json():
    output = json.loads(format_hook_output("UserPromptSubmit", "activity summary"))
    assert output == {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": "activity summary",
        }
    }


def test_format_hook_output_strips_non_alpha_characters():
    output = json.loads(format_hook_output("post-tool-use-123", "ctx"))
    assert output["hookSpecificOutput"]["hookEventName"] == "posttooluse"
