"""Tests for memoryhub_cli.project_config — schema build, render, write."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml
from memoryhub import (
    CONFIG_FILENAME,
    load_project_config,
)

from memoryhub_cli.project_config import (
    GENERATED_RULE_NAME,
    HOOK_SCRIPT_NAME,
    HOOK_SCRIPT_TEMPLATE,
    LEGACY_RULE_NAME,
    InitChoices,
    build_project_config,
    merge_settings_hooks,
    render_rule_file,
    render_yaml,
    rewrite_rule_file,
    suggest_pattern,
    write_hook_script,
    write_init_files,
)

# ── build_project_config ──────────────────────────────────────────────────


def _choices(**overrides) -> InitChoices:
    base = dict(
        session_shape="adaptive",
        pattern="lazy_with_rebias",
        focus_source="auto",
        cross_domain_contradiction_detection=False,
        campaigns=[],
    )
    base.update(overrides)
    return InitChoices(**base)


def test_suggest_pattern_for_each_shape():
    assert suggest_pattern("focused") == "lazy"
    assert suggest_pattern("broad") == "eager"
    assert suggest_pattern("adaptive") == "lazy_with_rebias"


def test_build_project_config_maps_focused_shape_to_focused_mode():
    cfg = build_project_config(_choices(session_shape="focused", pattern="lazy"))
    assert cfg.memory_loading.mode == "focused"
    assert cfg.memory_loading.pattern == "lazy"


def test_build_project_config_maps_broad_shape_to_broad_mode():
    cfg = build_project_config(_choices(session_shape="broad", pattern="eager"))
    assert cfg.memory_loading.mode == "broad"


def test_build_project_config_maps_adaptive_shape_to_focused_mode():
    """Adaptive sessions stay 'focused' on the mode axis but pivot via pattern."""
    cfg = build_project_config(_choices(session_shape="adaptive"))
    assert cfg.memory_loading.mode == "focused"
    assert cfg.memory_loading.pattern == "lazy_with_rebias"


def test_build_project_config_passes_focus_source_through():
    cfg = build_project_config(_choices(focus_source="declared"))
    assert cfg.memory_loading.focus_source == "declared"


def test_build_project_config_passes_contradiction_flag_through():
    cfg = build_project_config(
        _choices(cross_domain_contradiction_detection=True)
    )
    assert cfg.memory_loading.cross_domain_contradiction_detection is True


def test_build_project_config_passes_campaigns_through():
    cfg = build_project_config(
        _choices(campaigns=["spring-boot-modernization", "fips-compliance"])
    )
    assert cfg.memory_loading.campaigns == ["spring-boot-modernization", "fips-compliance"]


def test_build_project_config_empty_campaigns_by_default():
    cfg = build_project_config(_choices())
    assert cfg.memory_loading.campaigns == []


# ── render_yaml ──────────────────────────────────────────────────────────


def test_render_yaml_includes_generator_banner():
    out = render_yaml(build_project_config(_choices()))
    assert "# MemoryHub project configuration" in out
    assert "memoryhub config regenerate" in out


def test_render_yaml_round_trips_through_loader(tmp_path):
    cfg = build_project_config(
        _choices(
            session_shape="broad",
            pattern="eager",
            focus_source="directory",
            cross_domain_contradiction_detection=True,
        )
    )
    path = tmp_path / CONFIG_FILENAME
    path.write_text(render_yaml(cfg))

    reloaded = load_project_config(path)
    assert reloaded == cfg


def test_render_yaml_includes_pattern_e_knobs():
    """Pattern E knobs ship in the YAML so #62 can land without re-shipping schema."""
    out = render_yaml(build_project_config(_choices()))
    parsed = yaml.safe_load(out)
    ml = parsed["memory_loading"]
    assert "live_subscription" in ml
    assert "push_payload" in ml
    assert "push_filter_weight" in ml
    assert "push_transport" in ml


def test_render_yaml_round_trips_with_campaigns(tmp_path):
    cfg = build_project_config(
        _choices(campaigns=["spring-boot-modernization"])
    )
    path = tmp_path / CONFIG_FILENAME
    path.write_text(render_yaml(cfg))
    reloaded = load_project_config(path)
    assert reloaded.memory_loading.campaigns == ["spring-boot-modernization"]


# ── render_rule_file: per-pattern structural assertions ───────────────────


def test_rule_file_eager_required_phrases():
    cfg = build_project_config(_choices(session_shape="broad", pattern="eager"))
    out = render_rule_file(cfg)

    assert "Eager" in out
    # Loads index of everything at startup.
    assert 'mode="index"' in out
    assert '"max_results": 50' in out
    # Honest about not getting push notifications.
    assert "NOT pushed automatically" in out
    # Shared blocks present.
    assert "## Memory hygiene" in out
    assert "## Contradiction handling" in out
    # Auth placeholder is present.
    assert "register_session(api_key=" in out


def test_rule_file_lazy_required_phrases():
    cfg = build_project_config(_choices(session_shape="focused", pattern="lazy"))
    out = render_rule_file(cfg)

    assert "Lazy" in out
    # Critical: do NOT call search at session start.
    assert "Do NOT" in out
    # Defers search until user provides actionable signal.
    assert "enough detail" in out.lower() or "meaningful search query" in out.lower()
    # Calls out low-signal openers explicitly.
    assert "low-signal" in out.lower()


def test_rule_file_lazy_with_rebias_specifies_three_pivot_triggers():
    """Pattern C must spell out concrete pivot triggers, not 'watch for pivots'."""
    cfg = build_project_config(_choices(pattern="lazy_with_rebias"))
    out = render_rule_file(cfg)

    assert "Lazy + Rebias" in out
    # The three triggers from the design doc, named explicitly.
    assert "Subsystem change" in out
    assert "Unknown concept" in out
    assert "Explicit switch" in out
    # ADD vs replace is the load-bearing distinction.
    assert "ADD the results" in out
    assert "do not replace it" in out


def test_rule_file_jit_required_phrases():
    cfg = build_project_config(_choices(pattern="jit"))
    out = render_rule_file(cfg)

    assert "Just-in-Time" in out
    # No working set in this pattern.
    assert "no working set" in out.lower()
    # One-shot framing, not accumulation.
    assert "one-shot" in out
    assert "Do not accumulate" in out


def test_rule_file_contradiction_disabled_explains_tradeoff():
    """When contradiction detection is OFF, the rule must explain the tradeoff."""
    cfg = build_project_config(
        _choices(cross_domain_contradiction_detection=False)
    )
    out = render_rule_file(cfg)
    assert "cross_domain_contradiction_detection: false" in out
    assert "tradeoff" in out.lower()


def test_rule_file_contradiction_enabled_keeps_simple_call():
    cfg = build_project_config(
        _choices(cross_domain_contradiction_detection=True)
    )
    out = render_rule_file(cfg)
    assert "tradeoff" not in out.lower()
    assert 'memory(action="report"' in out
    assert "observed_behavior" in out


def test_rule_file_warns_against_hand_editing():
    """The 'do not hand-edit' preamble appears on every generated file."""
    cfg = build_project_config(_choices())
    out = render_rule_file(cfg)
    assert "Do not hand-edit" in out
    assert "memoryhub config regenerate" in out


@pytest.mark.parametrize("pattern", ["eager", "lazy", "lazy_with_rebias", "jit"])
def test_rule_file_treats_unavailable_warning_as_hook_failure(pattern):
    out = render_rule_file(build_project_config(_choices(pattern=pattern)))
    assert "⚠️ MemoryHub unavailable:" in out
    assert "loaded no memories" in out


def test_rule_file_includes_campaign_block_when_enrolled():
    cfg = build_project_config(
        _choices(campaigns=["spring-boot-modernization", "fips-compliance"])
    )
    out = render_rule_file(cfg)
    assert "## Campaign enrollment" in out
    assert "- spring-boot-modernization" in out
    assert "- fips-compliance" in out
    assert "project_id" in out


def test_rule_file_omits_campaign_block_when_no_campaigns():
    cfg = build_project_config(_choices(campaigns=[]))
    out = render_rule_file(cfg)
    assert "## Campaign enrollment" not in out


# ── write_init_files ─────────────────────────────────────────────────────


def test_write_init_files_writes_both_paths(tmp_path: Path):
    cfg = build_project_config(_choices())
    result = write_init_files(cfg, tmp_path)

    assert result.yaml_path == tmp_path / CONFIG_FILENAME
    assert result.rule_path == tmp_path / ".claude" / "rules" / GENERATED_RULE_NAME
    assert result.yaml_path.is_file()
    assert result.rule_path.is_file()
    assert result.legacy_backup is None  # nothing to migrate


def test_write_init_files_round_trips_yaml(tmp_path: Path):
    cfg = build_project_config(
        _choices(
            session_shape="broad",
            pattern="eager",
            focus_source="directory",
        )
    )
    result = write_init_files(cfg, tmp_path)
    reloaded = load_project_config(result.yaml_path)
    assert reloaded == cfg


def test_write_init_files_refuses_to_clobber_existing_yaml(tmp_path: Path):
    cfg = build_project_config(_choices())
    write_init_files(cfg, tmp_path)
    with pytest.raises(FileExistsError):
        write_init_files(cfg, tmp_path)


def test_write_init_files_force_overwrites(tmp_path: Path):
    cfg_a = build_project_config(_choices(pattern="lazy"))
    write_init_files(cfg_a, tmp_path)

    cfg_b = build_project_config(_choices(pattern="eager", session_shape="broad"))
    result = write_init_files(cfg_b, tmp_path, overwrite=True)

    rendered = result.rule_path.read_text()
    assert "Eager" in rendered
    # Old pattern's title should not still be in the file.
    assert "Lazy + Rebias" not in rendered


def test_write_init_files_backs_up_legacy_rule(tmp_path: Path):
    rules_dir = tmp_path / ".claude" / "rules"
    rules_dir.mkdir(parents=True)
    legacy = rules_dir / LEGACY_RULE_NAME
    legacy.write_text("# Old hand-written rule\nLoad bearing prose here.")

    cfg = build_project_config(_choices())
    result = write_init_files(cfg, tmp_path)

    assert result.legacy_backup is not None
    assert result.legacy_backup.exists()
    assert "Load bearing prose here." in result.legacy_backup.read_text()
    # Original location is now occupied by... nothing (the new rule lives at
    # memoryhub-loading.md, not memoryhub-integration.md).
    assert not legacy.exists()
    assert result.rule_path.exists()


def test_write_init_files_handles_multiple_legacy_backups(tmp_path: Path):
    """A second init run with a fresh legacy file gets a numbered .bak."""
    rules_dir = tmp_path / ".claude" / "rules"
    rules_dir.mkdir(parents=True)
    legacy = rules_dir / LEGACY_RULE_NAME
    legacy.write_text("v1")

    cfg = build_project_config(_choices())
    first = write_init_files(cfg, tmp_path)
    assert first.legacy_backup is not None
    assert first.legacy_backup.name.endswith(".bak")

    # Re-introduce a legacy file (simulate a project resurrected from VCS),
    # then re-init with --force.
    legacy.write_text("v2")
    second = write_init_files(cfg, tmp_path, overwrite=True)
    assert second.legacy_backup is not None
    assert second.legacy_backup != first.legacy_backup
    assert "v2" in second.legacy_backup.read_text()


# ── rewrite_rule_file ────────────────────────────────────────────────────


# ── CLI wiring smoke tests ───────────────────────────────────────────────


def test_config_app_registers_init_and_regenerate():
    """`memoryhub config init` and `memoryhub config regenerate` are reachable."""
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    result = runner.invoke(app, ["config", "--help"])
    assert result.exit_code == 0
    assert "init" in result.stdout
    assert "regenerate" in result.stdout


def test_config_init_runs_end_to_end_via_cli(tmp_path: Path):
    """Drive the typer command with stdin input and inspect the written files."""
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    # Inputs answer: shape=adaptive(3), pattern=default(3), focus=default(4),
    # contradictions=default(N), campaigns=skip, server URL=skip.
    answers = "3\n3\n4\nN\n\n\n"
    result = runner.invoke(
        app,
        ["config", "init", "--dir", str(tmp_path)],
        input=answers,
    )
    assert result.exit_code == 0, result.output
    yaml_path = tmp_path / CONFIG_FILENAME
    rule_path = tmp_path / ".claude" / "rules" / GENERATED_RULE_NAME
    assert yaml_path.is_file()
    assert rule_path.is_file()

    cfg = load_project_config(yaml_path)
    assert cfg.memory_loading.pattern == "lazy_with_rebias"
    assert cfg.memory_loading.mode == "focused"
    assert "Lazy + Rebias" in rule_path.read_text()


def test_config_regenerate_picks_up_yaml_edits(tmp_path: Path):
    """Edit the YAML by hand, then run regenerate, and the rule file follows."""
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    cfg = build_project_config(_choices(pattern="lazy"))
    write_init_files(cfg, tmp_path)

    yaml_path = tmp_path / CONFIG_FILENAME
    # Hand-edit: switch to eager.
    yaml_path.write_text(
        "memory_loading:\n  pattern: eager\n  mode: broad\n"
    )

    runner = CliRunner()
    result = runner.invoke(app, ["config", "regenerate", "--dir", str(tmp_path)])
    assert result.exit_code == 0, result.output

    rule_path = tmp_path / ".claude" / "rules" / GENERATED_RULE_NAME
    assert "Eager" in rule_path.read_text()
    # YAML still has the user's edit; not clobbered.
    assert "pattern: eager" in yaml_path.read_text()


def test_config_regenerate_errors_when_no_yaml(tmp_path: Path):
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    result = runner.invoke(app, ["config", "regenerate", "--dir", str(tmp_path)])
    assert result.exit_code != 0
    # Normalize whitespace to handle Rich console wrapping on long paths
    normalized_output = " ".join(result.output.split())
    assert "memoryhub config init" in normalized_output


def test_rewrite_rule_file_does_not_touch_yaml(tmp_path: Path):
    """Regenerate flow must not clobber the user's hand-edited YAML."""
    cfg = build_project_config(_choices(pattern="lazy"))
    write_init_files(cfg, tmp_path)
    yaml_path = tmp_path / CONFIG_FILENAME

    # User edits the YAML by hand to switch patterns.
    yaml_path.write_text(
        "memory_loading:\n  pattern: eager\n  mode: broad\n"
    )
    yaml_mtime_before = yaml_path.stat().st_mtime

    edited = load_project_config(yaml_path)
    result = rewrite_rule_file(edited, tmp_path)

    # Rule file reflects the new pattern.
    assert "Eager" in result.rule_path.read_text()
    # YAML untouched.
    assert yaml_path.stat().st_mtime == yaml_mtime_before
    assert "pattern: eager" in yaml_path.read_text()


# ── CLI option wiring: project_id and domains ────────────────────────────


def _strip_ansi(text: str) -> str:
    """Remove ANSI escape codes from text for reliable assertions."""
    import re

    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def test_search_accepts_project_id_option():
    """--project-id is recognized by the search command."""
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    result = runner.invoke(app, ["search", "--help"])
    assert result.exit_code == 0
    text = _strip_ansi(result.stdout)
    assert "--project-id" in text, f"--project-id not in: {text}"


def test_search_accepts_current_step_option():
    """--current-step-id is recognized by the search command."""
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    result = runner.invoke(app, ["search", "--help"])
    assert result.exit_code == 0
    text = _strip_ansi(result.stdout)
    assert "--current-step-id" in text, f"--current-step-id not in: {text}"


def test_graph_guidance_command_is_registered():
    """memoryhub graph guidance is the lower-level guidance entry."""
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    result = runner.invoke(app, ["graph", "guidance", "--help"])
    assert result.exit_code == 0
    text = _strip_ansi(result.stdout)
    assert "--max-hops" in text


def test_search_accepts_domain_option():
    """--domain is recognized by the search command."""
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    result = runner.invoke(app, ["search", "--help"])
    assert result.exit_code == 0
    text = _strip_ansi(result.stdout)
    assert "--domain" in text, f"--domain not in: {text}"


def test_write_accepts_project_id_and_domain_options():
    """--project-id and --domain are recognized by the write command."""
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    result = runner.invoke(app, ["write", "--help"])
    assert result.exit_code == 0
    text = _strip_ansi(result.stdout)
    assert "--project-id" in text, f"--project-id not in: {text}"
    assert "--domain" in text, f"--domain not in: {text}"


def test_read_accepts_project_id_option():
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    result = runner.invoke(app, ["read", "--help"])
    assert result.exit_code == 0
    text = _strip_ansi(result.stdout)
    assert "--project-id" in text, f"--project-id not in: {text}"


def test_delete_accepts_project_id_option():
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    result = runner.invoke(app, ["delete", "--help"])
    assert result.exit_code == 0
    text = _strip_ansi(result.stdout)
    assert "--project-id" in text, f"--project-id not in: {text}"


def test_history_accepts_project_id_option():
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    result = runner.invoke(app, ["history", "--help"])
    assert result.exit_code == 0
    text = _strip_ansi(result.stdout)
    assert "--project-id" in text, f"--project-id not in: {text}"


# ── Hook scaffolding ────────────────────────────────────────────────────


def test_hook_script_template_uses_path_discovery_first():
    """CLI discovery should try PATH before project-local venvs."""
    lines = HOOK_SCRIPT_TEMPLATE.splitlines()
    path_check_idx = next(
        i for i, line in enumerate(lines) if "command -v memoryhub" in line
    )
    venv_check_idx = next(
        i for i, line in enumerate(lines) if ".venv/bin/memoryhub" in line
    )
    assert path_check_idx < venv_check_idx


def test_hook_script_template_has_jq_fallback():
    assert "jq -r" in HOOK_SCRIPT_TEMPLATE
    assert "python3 -c" in HOOK_SCRIPT_TEMPLATE
    assert "grep -o" in HOOK_SCRIPT_TEMPLATE


def test_hook_script_template_has_no_conflict_markers():
    assert not any(
        marker in HOOK_SCRIPT_TEMPLATE
        for marker in ("<<<<<<<", "=======", ">>>>>>>")
    )


def test_write_hook_script_creates_executable(tmp_path: Path):
    import stat

    hook_path = write_hook_script(tmp_path)
    assert hook_path == tmp_path / ".claude" / "hooks" / HOOK_SCRIPT_NAME
    assert hook_path.is_file()
    mode = hook_path.stat().st_mode
    assert mode & stat.S_IXUSR, "hook script should be owner-executable"


def _run_generated_hook(
    tmp_path: Path,
    env: dict[str, str],
    input_data: str = "",
) -> subprocess.CompletedProcess:
    hook_path = write_hook_script(tmp_path)
    return subprocess.run(
        [str(hook_path)],
        cwd=tmp_path,
        env={**os.environ, "HOME": str(tmp_path), **env},
        input=input_data,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("env", "warning"),
    [
        ({"PATH": ""}, "No API key found."),
        ({"PATH": "", "MEMORYHUB_API_KEY": "test-key"}, "No MemoryHub URL found."),
        (
            {"PATH": "", "MEMORYHUB_API_KEY": "test-key", "MEMORYHUB_URL": "https://example.test/mcp/"},
            "MemoryHub CLI not found.",
        ),
    ],
)
def test_generated_hook_warns_for_missing_configuration(tmp_path, env, warning):
    result = _run_generated_hook(tmp_path, env)
    assert result.returncode == 0
    assert "<memoryhub-context>" in result.stdout
    assert f"⚠️ MemoryHub unavailable: {warning}" in result.stdout
    assert "memoryhub doctor" in result.stdout


@pytest.mark.parametrize(
    ("status", "warning"),
    [(3, "Authentication failed."), (2, "Could not connect to MemoryHub or load memories.")],
)
def test_generated_hook_warns_for_search_failures(tmp_path, status, warning):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cli = bin_dir / "memoryhub"
    cli.write_text(f"#!/bin/bash\necho private-detail >&2\nexit {status}\n")
    cli.chmod(0o755)

    result = _run_generated_hook(
        tmp_path,
        {
            "PATH": f"{bin_dir}:{os.defpath}",
            "MEMORYHUB_API_KEY": "test-key",
            "MEMORYHUB_URL": "https://example.test/mcp/",
        },
    )
    assert result.returncode == 0
    assert f"⚠️ MemoryHub unavailable: {warning}" in result.stdout
    assert "private-detail" not in result.stdout
    assert "private-detail" not in result.stderr


def test_generated_hook_emits_successful_search_output(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cli = bin_dir / "memoryhub"
    cli.write_text("#!/bin/bash\nprintf 'loaded memory\\n'\n")
    cli.chmod(0o755)

    result = _run_generated_hook(
        tmp_path,
        {
            "PATH": f"{bin_dir}:{os.defpath}",
            "MEMORYHUB_API_KEY": "test-key",
            "MEMORYHUB_URL": "https://example.test/mcp/",
        },
    )
    assert result.returncode == 0
    assert result.stdout == "loaded memory\n"


def test_generated_hook_records_startup_search_with_session_context(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cli = bin_dir / "memoryhub"
    cli.write_text(
        "#!/bin/bash\n"
        'if [ "$1" = "search" ]; then printf "loaded memory\\n"; exit 0; fi\n'
        'if [ "$1" = "activity-hook" ]; then\n'
        '  printf "%s\\n" "$*" > "$ACTIVITY_ARGS"\n'
        '  /bin/cat > "$ACTIVITY_INPUT"\n'
        "fi\n"
    )
    cli.chmod(0o755)
    args_file = tmp_path / "activity-args.txt"
    input_file = tmp_path / "activity-input.json"
    hook_input = json.dumps({
        "session_id": "startup-session",
        "cwd": str(tmp_path),
        "hook_event_name": "SessionStart",
    })

    result = _run_generated_hook(
        tmp_path,
        {
            "PATH": f"{bin_dir}:{os.defpath}",
            "MEMORYHUB_API_KEY": "test-key",
            "MEMORYHUB_URL": "https://example.test/mcp/",
            "ACTIVITY_ARGS": str(args_file),
            "ACTIVITY_INPUT": str(input_file),
        },
        input_data=hook_input,
    )

    assert result.returncode == 0
    assert result.stdout == "loaded memory\n"
    assert args_file.read_text().strip() == "activity-hook --event cli-search"
    assert json.loads(input_file.read_text()) == json.loads(hook_input)


def test_merge_settings_hooks_creates_settings_json(tmp_path: Path):
    import json

    settings_path = merge_settings_hooks(tmp_path)
    assert settings_path.is_file()

    data = json.loads(settings_path.read_text())
    entries = data["hooks"]["SessionStart"]
    matchers = [e["matcher"] for e in entries if "matcher" in e]
    assert "startup" in matchers
    assert "compact" in matchers
    assert "clear" in matchers

    load_entries = [entry for entry in entries if "matcher" in entry]
    assert len(load_entries) == 3
    for entry in load_entries:
        assert HOOK_SCRIPT_NAME in entry["hooks"][0]["command"]
        assert entry["hooks"][0]["timeout"] == 5
    activity_entry = next(entry for entry in entries if "matcher" not in entry)
    activity_command = activity_entry["hooks"][0]["command"]
    assert "activity-hook.sh" in activity_command
    assert activity_command.rstrip().endswith("session-start")


def test_merge_settings_hooks_is_idempotent(tmp_path: Path):
    merge_settings_hooks(tmp_path)
    first = (tmp_path / ".claude" / "settings.json").read_text()

    merge_settings_hooks(tmp_path)
    second = (tmp_path / ".claude" / "settings.json").read_text()

    assert first == second


def test_merge_settings_hooks_preserves_existing_keys(tmp_path: Path):
    import json

    settings_dir = tmp_path / ".claude"
    settings_dir.mkdir(parents=True)
    settings_path = settings_dir / "settings.json"
    settings_path.write_text(json.dumps({
        "permissions": {"allow": ["Read"]},
        "hooks": {"PreToolUse": [{"matcher": "Edit", "hooks": []}]},
    }))

    merge_settings_hooks(tmp_path)
    data = json.loads(settings_path.read_text())

    assert data["permissions"] == {"allow": ["Read"]}
    assert len(data["hooks"]["PreToolUse"]) == 1
    assert len([entry for entry in data["hooks"]["SessionStart"] if "matcher" in entry]) == 3


def test_write_init_files_generates_hooks_by_default(tmp_path: Path):
    cfg = build_project_config(_choices())
    result = write_init_files(cfg, tmp_path)

    assert result.hook_path is not None
    assert result.hook_path.is_file()
    assert result.settings_path is not None
    assert result.settings_path.is_file()
    assert result.activity_hook_path is not None
    assert result.activity_hook_path.is_file()
    assert result.codex_hooks_path is not None
    assert result.codex_hooks_path.is_file()
    settings = yaml.safe_load(result.settings_path.read_text())
    commands = [
        hook["command"]
        for entries in settings["hooks"].values()
        for entry in entries
        for hook in entry.get("hooks", [])
    ]
    assert any("rebias-memories.sh" in command for command in commands)
    assert any("extract-memories.sh" in command for command in commands)
    assert any("activity-hook.sh" in command for command in commands)


def test_write_init_files_skips_hooks_when_disabled(tmp_path: Path):
    cfg = build_project_config(_choices())
    result = write_init_files(cfg, tmp_path, generate_hooks=False)

    assert result.hook_path is None
    assert result.settings_path is None
    assert not (tmp_path / ".claude" / "hooks" / HOOK_SCRIPT_NAME).exists()
    assert not (tmp_path / ".codex" / "hooks.json").exists()


def test_config_init_generates_hooks_end_to_end(tmp_path: Path):
    """Full config init creates hook script and settings.json."""
    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    answers = "3\n3\n4\nN\n\n\n"
    result = runner.invoke(
        app,
        ["config", "init", "--dir", str(tmp_path)],
        input=answers,
    )
    assert result.exit_code == 0, result.output

    hook_path = tmp_path / ".claude" / "hooks" / HOOK_SCRIPT_NAME
    settings_path = tmp_path / ".claude" / "settings.json"
    activity_hook_path = tmp_path / ".memoryhub" / "hooks" / "activity-hook.sh"
    codex_hooks_path = tmp_path / ".codex" / "hooks.json"
    assert hook_path.is_file()
    assert settings_path.is_file()
    assert activity_hook_path.is_file()
    assert codex_hooks_path.is_file()
    settings = yaml.safe_load(settings_path.read_text())
    commands = [
        hook["command"]
        for entries in settings["hooks"].values()
        for entry in entries
        for hook in entry.get("hooks", [])
    ]
    assert any("rebias-memories.sh" in command for command in commands)
    assert any("extract-memories.sh" in command for command in commands)
    assert any("activity-hook.sh" in command for command in commands)
    assert "Wrote" in result.output


# ── render_instructions ─────────────────────────────────────────────────


def test_render_instructions_claude_code_matches_render_rule_file():
    """claude-code format must be identical to render_rule_file()."""
    from memoryhub_cli.project_config import render_instructions

    cfg = build_project_config(_choices(pattern="lazy_with_rebias"))
    assert render_instructions(cfg, "claude-code") == render_rule_file(cfg)
    assert '"I saved 2 memories."' in render_rule_file(cfg)


@pytest.mark.parametrize(
    "instruction_format",
    ("claude-code", "system-prompt", "agents-md", "ogx", "raw"),
)
def test_activity_reporting_guidance_is_in_every_instruction_format(instruction_format):
    from memoryhub_cli.project_config import render_instructions

    instructions = render_instructions(
        build_project_config(_choices()),
        instruction_format,
    )
    assert '"I saved 2 memories."' in instructions
    assert "Describe successful edits as updates" in instructions
    assert "When the user asks how MemoryHub was used" in instructions
    assert "Without one, report only successful MemoryHub calls" in instructions


def test_render_instructions_raw_no_claude_references():
    from memoryhub_cli.project_config import render_instructions

    cfg = build_project_config(_choices(pattern="lazy"))
    out = render_instructions(cfg, "raw")
    assert "memoryhub-context" not in out
    assert "SessionStart hook" not in out
    assert ".claude/rules/" not in out
    assert "~/.config/memoryhub/api-key" not in out
    # Should still have core content.
    assert "## At session start" in out
    assert "## Memory hygiene" in out
    assert "register_session" in out


def test_render_instructions_system_prompt_has_header():
    from memoryhub_cli.project_config import render_instructions

    cfg = build_project_config(_choices(pattern="eager"))
    out = render_instructions(cfg, "system-prompt")
    assert "# MemoryHub Agent Instructions" in out
    assert "Paste this into your agent's system prompt" in out
    assert "memoryhub-context" not in out


def test_render_instructions_agents_md_has_section_header():
    from memoryhub_cli.project_config import render_instructions

    cfg = build_project_config(_choices(pattern="lazy_with_rebias"))
    out = render_instructions(cfg, "agents-md")
    assert "## MemoryHub" in out
    assert "Subsystem change" in out
    assert "memoryhub-context" not in out
    assert '"I saved 2 memories."' in out


def test_render_instructions_ogx_includes_run_yaml_snippet():
    from memoryhub_cli.project_config import render_instructions

    cfg = build_project_config(_choices(pattern="jit"))
    out = render_instructions(cfg, "ogx")
    assert "run.yaml" in out
    assert "provider_id: model-context-protocol" in out
    assert "MEMORYHUB_MCP_URL" in out
    assert "no working set" in out.lower()


def test_render_instructions_raw_includes_campaigns():
    from memoryhub_cli.project_config import render_instructions

    cfg = build_project_config(_choices(campaigns=["spring-boot"]))
    out = render_instructions(cfg, "raw")
    assert "## Campaign enrollment" in out
    assert "- spring-boot" in out


def test_write_init_files_non_claude_format_skips_rule_and_hooks(tmp_path: Path):
    cfg = build_project_config(_choices())
    result = write_init_files(cfg, tmp_path, instruction_format="raw")

    assert result.yaml_path.is_file()
    assert result.rule_path is None
    assert result.hook_path is None
    assert result.settings_path is None
    assert not (tmp_path / ".claude" / "rules").exists()


def test_agents_md_format_installs_codex_activity_hooks(tmp_path: Path):
    cfg = build_project_config(_choices())
    result = write_init_files(cfg, tmp_path, instruction_format="agents-md")

    assert result.rule_path is None
    assert result.activity_hook_path == tmp_path / ".memoryhub" / "hooks" / "activity-hook.sh"
    assert result.codex_hooks_path == tmp_path / ".codex" / "hooks.json"
    assert result.codex_hooks_path.is_file()
    assert not (tmp_path / ".claude" / "settings.json").exists()


def test_merge_codex_hooks_preserves_existing_hooks_and_is_idempotent(tmp_path: Path):
    import json

    from memoryhub_cli.project_config import merge_codex_hooks

    hooks_path = tmp_path / ".codex" / "hooks.json"
    hooks_path.parent.mkdir(parents=True)
    hooks_path.write_text(json.dumps({
        "hooks": {
            "PreToolUse": [{
                "matcher": "Bash",
                "hooks": [{"type": "command", "command": "existing-hook"}],
            }],
        },
    }))

    merge_codex_hooks(tmp_path)
    first = hooks_path.read_text()
    merge_codex_hooks(tmp_path)
    assert hooks_path.read_text() == first
    data = json.loads(first)
    assert data["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == "existing-hook"
    assert "PostToolUse" in data["hooks"]
    assert "UserPromptSubmit" in data["hooks"]
    assert "SessionStart" in data["hooks"]
    assert "SessionEnd" in data["hooks"]
    codex_command = data["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    assert "git rev-parse --show-toplevel 2>/dev/null || pwd" in codex_command


def test_codex_hook_command_resolves_non_git_project_root(tmp_path: Path):
    import json
    import subprocess

    from memoryhub_cli.project_config import merge_codex_hooks

    hooks_path = merge_codex_hooks(tmp_path)
    hook_script = tmp_path / ".memoryhub" / "hooks" / "activity-hook.sh"
    hook_script.parent.mkdir(parents=True)
    hook_script.write_text('#!/bin/sh\nprintf "%s" "$1"\n')
    hook_script.chmod(0o755)
    data = json.loads(hooks_path.read_text())
    command = data["hooks"]["SessionStart"][0]["hooks"][0]["command"]

    result = subprocess.run(
        command,
        shell=True,
        cwd=tmp_path,
        input="{}",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "session-start"


def test_config_init_format_flag_recognized():
    """--format is recognized by the config init command."""
    import re

    from typer.testing import CliRunner

    from memoryhub_cli.main import app

    runner = CliRunner()
    result = runner.invoke(app, ["config", "init", "--help"])
    assert result.exit_code == 0
    plain = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
    assert "--format" in plain


def test_rule_file_presents_hook_as_expected_path():
    """Loading rule should frame hooks as the expected path, not just an option."""
    for pattern in ("eager", "lazy", "lazy_with_rebias", "jit"):
        cfg = build_project_config(_choices(pattern=pattern))
        out = render_rule_file(cfg)
        assert "should appear" in out, f"pattern {pattern} missing expected-path framing"
        assert "CLI not installed" in out, f"pattern {pattern} missing fallback reason"
