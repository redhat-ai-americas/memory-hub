"""MemoryHub CLI — terminal interface for centralized agent memory."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import warnings
from datetime import datetime, timezone
from enum import Enum
from importlib.metadata import version as pkg_version
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import typer
from memoryhub import CONFIG_FILENAME, ConfigError, load_project_config
from memoryhub.exceptions import (
    AuthenticationError,
    ConflictError,
    ConnectionFailedError,
    CurationVetoError,
    MemoryHubError,
    NotFoundError,
    PermissionDeniedError,
    ToolError,
    ValidationError,
)
from rich.table import Table

from memoryhub_cli.admin import admin_app
from memoryhub_cli.config import (
    get_api_key,
    get_connection_params,
    get_server_url,
    load_config,
    read_credentials_section,
    save_config,
)
from memoryhub_cli.export import export_app
from memoryhub_cli.output import (
    EXIT_AUTH_ERROR,
    EXIT_CLIENT_ERROR,
    EXIT_SERVER_ERROR,
    OutputFormat,
    console,
    err_console,
    handle_error,
    json_success,
)
from memoryhub_cli.persona import persona_app
from memoryhub_cli.project_config import (
    FocusSource,
    InitChoices,
    LoadingPattern,
    SessionShape,
    build_project_config,
    render_instructions,
    rewrite_rule_file,
    suggest_pattern,
    write_init_files,
)

_log = logging.getLogger(__name__)
_MAX_TESTED_PYTHON = (3, 13)
_DOCTOR_SESSION_EXPIRY_WARNING_SECONDS = 5 * 60


class DoctorEdition(str, Enum):
    auto = "auto"
    local = "local"
    cluster = "cluster"


def _version_callback(value: bool) -> None:
    if value:
        print(f"memoryhub {pkg_version('memoryhub-cli')}")  # noqa: T201
        raise typer.Exit()


app = typer.Typer(
    name="memoryhub",
    no_args_is_help=True,
)


@app.callback()
def main(
    version: bool = typer.Option(
        False, "--version", "-V", callback=_version_callback, is_eager=True,
        help="Show version and exit.",
    ),
) -> None:
    """CLI client for MemoryHub — centralized, governed memory for AI agents."""
    if sys.version_info[:2] > _MAX_TESTED_PYTHON:
        warnings.warn(
            f"memoryhub-cli is tested on Python 3.10-{_MAX_TESTED_PYTHON[1]}. "
            f"You are running {sys.version_info[0]}.{sys.version_info[1]}, "
            f"which may cause import errors (e.g., fastmcp namespace packages). "
            f"Consider using Python {_MAX_TESTED_PYTHON[1]} or earlier.",
            stacklevel=2,
        )


config_app = typer.Typer(
    name="config",
    help="Manage project-level MemoryHub configuration (.memoryhub.yaml).",
    no_args_is_help=True,
)
app.add_typer(config_app, name="config")
app.add_typer(admin_app, name="admin", help="Manage agents and OAuth clients")
app.add_typer(
    persona_app, name="persona", help="Persona compilation and standing profile management"
)
app.add_typer(export_app, name="export", help="Export memories to external formats")

graph_app = typer.Typer(
    name="graph",
    help="Manage memory relationships and similarity.",
    no_args_is_help=True,
)
app.add_typer(graph_app, name="graph")

curation_app = typer.Typer(
    name="curation",
    help="Report contradictions, resolve them, and manage curation rules.",
    no_args_is_help=True,
)
app.add_typer(curation_app, name="curation")

project_app = typer.Typer(
    name="project",
    help="Manage projects and membership.",
    no_args_is_help=True,
)
app.add_typer(project_app, name="project")

session_app = typer.Typer(
    name="session",
    help="Check session status and manage focus topics.",
    no_args_is_help=True,
)
app.add_typer(session_app, name="session")

entity_app = typer.Typer(
    name="entity",
    help="List, merge, and rename extracted entities.",
    no_args_is_help=True,
)
app.add_typer(entity_app, name="entity")

thread_app = typer.Typer(
    name="thread",
    help="Conversation thread operations.",
    no_args_is_help=True,
)
app.add_typer(thread_app, name="thread")


def _get_client(
    output: OutputFormat = OutputFormat.table,
    *,
    context: str | None = None,
):
    """Create a MemoryHubClient from config/env.

    Tries API key auth first (env var, key file, or config). Falls back to
    OAuth if no API key is available. When context is provided, resolve the
    named credentials section for the endpoint and API key.
    """
    from memoryhub import MemoryHubClient

    context_credentials = None
    if context is not None:
        context_credentials = read_credentials_section(context)
        if context_credentials is None:
            message = (
                f"MemoryHub context '{context}' was not found in "
                "~/.config/memoryhub/credentials. Add a matching section and retry."
            )
            if output == OutputFormat.json:
                payload = {
                    "status": "error",
                    "error": {"code": "missing_config", "message": message},
                }
                print(json.dumps(payload), file=sys.stderr)  # noqa: T201
                raise typer.Exit(EXIT_CLIENT_ERROR)
            err_console.print(
                f"Error (missing_config): {message}", markup=False
            )
            raise typer.Exit(EXIT_CLIENT_ERROR)

    api_key = get_api_key(context) if context is not None else get_api_key()
    if api_key:
        url = get_server_url(context) if context is not None else get_server_url()
        if not url:
            handle_error(
                "missing_config",
                "API key found but no server URL. "
                "Set MEMORYHUB_URL or run 'memoryhub login'.",
                output,
                EXIT_CLIENT_ERROR,
            )
        return MemoryHubClient(url=url, api_key=api_key)

    params = get_connection_params()
    if context is not None and context_credentials:
        # The context chooses its configured server URL unless MEMORYHUB_URL
        # explicitly overrides it. OAuth credentials remain in normal config.
        params["url"] = (
            os.environ.get("MEMORYHUB_URL", "").strip()
            or context_credentials.get("url")
            or params["url"]
        )
    missing = [k for k, v in params.items() if not v]
    if missing:
        handle_error(
            "missing_config",
            f"Missing configuration: {', '.join(missing)}. "
            "Run 'memoryhub login' or set environment variables.",
            output,
            EXIT_CLIENT_ERROR,
        )

    return MemoryHubClient(
        url=params["url"],
        auth_url=params["auth_url"],
        client_id=params["client_id"],
        client_secret=params["client_secret"],
    )


def _get_project_id_default() -> str | None:
    """Try to load project_id from .memoryhub.yaml.

    Returns, in priority order:
    1. An explicit ``project_id`` field from the config.
    2. The project directory name when campaigns are configured.
    3. None when no config exists or neither field is set.
    """
    try:
        config = load_project_config()  # auto-discovers .memoryhub.yaml
        if config.project_id:
            return config.project_id
        if config.memory_loading.campaigns:
            return Path.cwd().name
    except Exception:
        pass
    return None


def _print_compact(memories, project_id: str | None = None) -> None:
    """Print memories as content-only text for LLM context injection."""
    attr = f' project="{project_id}"' if project_id else ""
    print(f"<memoryhub-context{attr}>")  # noqa: T201
    for mem in memories:
        content = mem.content or mem.stub or ""
        for line in content.splitlines():
            print(f"- {line}")  # noqa: T201
    print("</memoryhub-context>")  # noqa: T201


def _run(coro):
    """Run an async coroutine."""
    return asyncio.run(coro)


def _run_command(coro, output: OutputFormat):
    """Run an async coroutine with structured error handling."""
    try:
        return asyncio.run(coro)
    except AuthenticationError as exc:
        handle_error("auth_failed", str(exc), output, EXIT_AUTH_ERROR)
    except (PermissionDeniedError, ValidationError, ConflictError, CurationVetoError) as exc:
        handle_error(type(exc).__name__.lower(), str(exc), output, EXIT_CLIENT_ERROR)
    except NotFoundError as exc:
        handle_error("not_found", str(exc), output, EXIT_CLIENT_ERROR)
    except (ConnectionFailedError, ToolError) as exc:
        handle_error("server_error", str(exc), output, EXIT_SERVER_ERROR)
    except MemoryHubError as exc:
        handle_error("error", str(exc), output, EXIT_SERVER_ERROR)


@app.command()
def login(
    url: str = typer.Option(..., prompt="MemoryHub MCP URL", help="MCP server URL"),
    auth_url: str = typer.Option(..., prompt="Auth service URL", help="OAuth 2.1 auth URL"),
    client_id: str = typer.Option(..., prompt="Client ID", help="OAuth client ID"),
    client_secret: str = typer.Option(
        ..., prompt="Client secret", hide_input=True, help="OAuth client secret"
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Configure connection to a MemoryHub instance.

    Credentials are stored in ~/.config/memoryhub/config.json (mode 600).
    Environment variables (MEMORYHUB_URL, etc.) take precedence over stored config.
    """
    save_config({
        "url": url,
        "auth_url": auth_url,
        "client_id": client_id,
        "client_secret": client_secret,
    })
    if output == OutputFormat.table:
        console.print("[green]Configuration saved.[/green]")  # noqa: T201

    # Test connectivity
    async def _test():
        from memoryhub import MemoryHubClient

        client = MemoryHubClient(
            url=url, auth_url=auth_url,
            client_id=client_id, client_secret=client_secret,
        )
        async with client:
            result = await client.search("test", max_results=1)
            return result

    try:
        _run(_test())
        if output == OutputFormat.json:
            json_success({"saved": True, "connection": "verified"})
        elif output == OutputFormat.table:
            console.print("[green]Connection verified.[/green]")  # noqa: T201
    except Exception as exc:
        if output == OutputFormat.json:
            json_success({"saved": True, "connection": "failed", "warning": str(exc)})
        elif output == OutputFormat.table:
            err_console.print(f"[yellow]Warning: connection test failed: {exc}[/yellow]")  # noqa: T201
            err_console.print("Credentials saved anyway. Check URL and credentials.")  # noqa: T201


@app.command()
def search(
    query: str = typer.Argument(..., help="Search query"),
    scope: str | None = typer.Option(None, "--scope", "-s", help="Filter by scope"),
    max_results: int = typer.Option(10, "--max", "-n", help="Maximum results"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    domains: list[str] | None = typer.Option(
        None, "--domain", help="Domain tags to boost",
    ),
    content_type: str | None = typer.Option(
        None,
        "--content-type",
        help="Filter by content type: experiential, knowledge, behavioral, procedural",
    ),
    source: str | None = typer.Option(
        None, "--source", help="Filter by source: agent, dreaming, import",
    ),
    exclude_source: str | None = typer.Option(
        None, "--exclude-source", help="Exclude memories from a source (e.g. dreaming)",
    ),
    current_step_id: str | None = typer.Option(
        None,
        "--current-step-id",
        help=(
            "Current procedural step UUID. When set, skip ranking and return "
            "localized guidance. The query is required and ignored."
        ),
    ),
    max_hops: int = typer.Option(
        2,
        "--max-hops",
        help="Neighborhood size in edges. Used only with --current-step-id. Default 2, cap 5.",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o",
        help="Output format: table, json, quiet, compact",
    ),
):
    """Search memories using semantic similarity."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.search(
                query, scope=scope, max_results=max_results,
                project_id=_project_id, domains=domains or None,
                content_type=content_type,
                source=source, exclude_source=exclude_source,
                current_step_id=current_step_id,
                max_hops=max_hops,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return
    if output == OutputFormat.compact:
        _print_compact(result.results, _project_id)
        return

    if result.query_ignored:
        console.print(  # noqa: T201
            "[yellow]Query ignored.[/yellow] Localized guidance for the current step:"
        )
        text = result.results[0].content if result.results else ""
        console.print(text)  # noqa: T201
        if result.results and result.results[0].hop_count is not None:
            console.print(f"[dim]hop_count={result.results[0].hop_count}[/dim]")  # noqa: T201
        return

    if not result.results:
        console.print("[dim]No results found.[/dim]")  # noqa: T201
        return

    table = Table(title=f"Search: {query}")
    table.add_column("ID", style="dim", max_width=12)
    table.add_column("Scope", style="cyan")
    table.add_column("Weight", justify="right")
    table.add_column("Score", justify="right")
    table.add_column("Stub", max_width=60)

    for mem in result.results:
        score = f"{mem.relevance_score:.3f}" if mem.relevance_score else "-"
        table.add_row(
            str(mem.id)[:12],
            mem.scope,
            f"{mem.weight:.2f}",
            score,
            (mem.stub or mem.content)[:60],
        )

    console.print(table)  # noqa: T201
    more = " (more available)" if result.has_more else ""
    console.print(  # noqa: T201
        f"[dim]{len(result.results)} of {result.total_matching} matching{more}[/dim]"
    )


@app.command("list")
def list_memories(
    scope: str | None = typer.Option(None, "--scope", "-s", help="Filter by scope"),
    max_results: int = typer.Option(20, "--max", "-n", help="Maximum results"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID",
    ),
    content_type: str | None = typer.Option(
        None,
        "--content-type",
        help="Filter by content type: experiential, knowledge, behavioral, procedural",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet, compact",
    ),
):
    """List memories ordered by creation time (no semantic search)."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.list(
                scope=scope, max_results=max_results,
                project_id=_project_id, content_type=content_type,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result)
        return
    if output == OutputFormat.quiet:
        return

    memories = result.get("results", [])
    if output == OutputFormat.compact:
        # Build lightweight objects with .content/.stub for _print_compact
        from types import SimpleNamespace
        mems = [SimpleNamespace(**m) for m in memories]
        _print_compact(mems, _project_id)
        return

    if not memories:
        console.print("[dim]No memories found.[/dim]")  # noqa: T201
        return

    table = Table(title="Memories")
    table.add_column("ID", style="dim", max_width=12)
    table.add_column("Scope", style="cyan")
    table.add_column("Weight", justify="right")
    table.add_column("Stub", max_width=60)

    for mem in memories:
        table.add_row(
            str(mem.get("id", ""))[:12],
            mem.get("scope", ""),
            f"{mem.get('weight', 0):.2f}",
            (mem.get("stub") or mem.get("content", ""))[:60],
        )

    console.print(table)  # noqa: T201
    cursor = result.get("cursor")
    if cursor:
        console.print("[dim]More available. Use --cursor to paginate.[/dim]")  # noqa: T201


@app.command()
def reconstruct(
    scope: str | None = typer.Option(None, "--scope", "-s", help="Filter by scope"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    owner_id: str | None = typer.Option(
        None, "--owner-id", help="Override owner filter",
    ),
    max_results: int = typer.Option(20, "--max", "-n", help="Maximum results"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o",
        help="Output format: table, json, quiet, compact",
    ),
):
    """Retrieve behavioral memories (demonstrated patterns and approaches)."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.reconstruct(
                scope=scope, project_id=_project_id, owner_id=owner_id,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return
    if output == OutputFormat.compact:
        _print_compact(result.results, _project_id)
        return

    if not result.results:
        console.print("[dim]No behavioral memories found.[/dim]")  # noqa: T201
        return

    table = Table(title="Behavioral Memories")
    table.add_column("ID", style="dim", max_width=12)
    table.add_column("Scope", style="cyan")
    table.add_column("Weight", justify="right")
    table.add_column("Stub", max_width=60)

    for mem in result.results[:max_results]:
        table.add_row(
            str(mem.id)[:12],
            mem.scope,
            f"{mem.weight:.2f}",
            (mem.stub or mem.content)[:60],
        )

    console.print(table)  # noqa: T201


@app.command()
def read(
    memory_id: str = typer.Argument(..., help="Memory UUID"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Read a memory by ID."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.read(memory_id, project_id=_project_id)

    memory = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(memory.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[bold]{memory.scope}[/bold] | v{memory.version} | weight {memory.weight:.2f}")  # noqa: T201
    console.print(f"[dim]ID: {memory.id}[/dim]")  # noqa: T201
    console.print(f"[dim]Owner: {memory.owner_id}[/dim]")  # noqa: T201
    console.print()  # noqa: T201
    console.print(memory.content)  # noqa: T201

    if memory.branch_count:
        console.print(  # noqa: T201
            f"\n[dim]{memory.branch_count} branch(es). "
            f"Search or read by ID to inspect them.[/dim]"
        )


@app.command()
def write(
    content: str = typer.Argument(None, help="Memory content (reads from stdin if omitted)"),
    scope: str = typer.Option("user", "--scope", "-s", help="Memory scope"),
    weight: float = typer.Option(0.7, "--weight", "-w", help="Priority weight 0.0-1.0"),
    parent_id: str | None = typer.Option(None, "--parent", help="Parent memory ID"),
    branch_type: str | None = typer.Option(None, "--branch-type", help="Branch type"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    domains: list[str] | None = typer.Option(
        None, "--domain", help="Domain tags",
    ),
    content_type: str | None = typer.Option(
        None,
        "--content-type",
        help="Content type: experiential (default), knowledge, behavioral, or procedural",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Write a new memory.

    Content can be passed as an argument or piped via stdin.
    """
    if content is None:
        if sys.stdin.isatty():
            handle_error(
                "missing_content",
                "Provide content as argument or pipe via stdin.",
                output, EXIT_CLIENT_ERROR,
            )
        content = sys.stdin.read().strip()

    if not content:
        handle_error("empty_content", "Content cannot be empty.", output, EXIT_CLIENT_ERROR)

    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.write(
                content, scope=scope, weight=weight,
                parent_id=parent_id, branch_type=branch_type,
                project_id=_project_id, domains=domains or None,
                content_type=content_type,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    if result.curation.gated:
        err_console.print("[yellow]Write gated by curation.[/yellow]")  # noqa: T201
        err_console.print(f"  Reason: {result.curation.reason}")  # noqa: T201
        if result.curation.existing_memory_id:
            err_console.print(f"  Existing: {result.curation.existing_memory_id}")  # noqa: T201
        if result.curation.recommendation:
            err_console.print(f"  Recommendation: {result.curation.recommendation}")  # noqa: T201
        raise typer.Exit(EXIT_CLIENT_ERROR)

    mem = result.memory
    console.print(f"[green]Memory created:[/green] {mem.id}")  # noqa: T201
    console.print(f"  Scope: {mem.scope} | Weight: {mem.weight:.2f} | Version: {mem.version}")  # noqa: T201
    if result.curation.blocked:
        console.print("[yellow]Note: curation pipeline blocked this write.[/yellow]")  # noqa: T201
    elif result.curation.similar_count > 0:
        console.print(  # noqa: T201
            f"[dim]Curation: {result.curation.similar_count} similar memories found"
            f" (nearest score: {result.curation.nearest_score:.3f})[/dim]"
        )


@app.command()
def delete(
    memory_id: str = typer.Argument(..., help="Memory UUID to delete"),
    force: bool = typer.Option(False, "--force", "-f", help="Skip confirmation"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Soft-delete a memory and its version chain."""
    if not force and output == OutputFormat.table:
        confirm = typer.confirm(f"Delete memory {memory_id} and all versions?")
        if not confirm:
            raise typer.Abort()
    elif not force:
        handle_error(
            "confirmation_required",
            "Delete requires --force in non-interactive mode.",
            output,
            EXIT_CLIENT_ERROR,
        )

    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.delete(memory_id, project_id=_project_id)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(  # noqa: T201
        f"[green]Deleted:[/green] {result.total_deleted} nodes "
        f"({result.versions_deleted} versions, {result.branches_deleted} branches)"
    )


@app.command()
def update(
    memory_id: str = typer.Argument(..., help="Memory UUID to update"),
    content: str | None = typer.Argument(
        None,
        help="New content (reads from stdin if omitted and stdin is not a tty)",
    ),
    weight: float | None = typer.Option(
        None, "--weight", "-w", help="New priority weight 0.0-1.0",
    ),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    domains: list[str] | None = typer.Option(
        None, "--domain", help="Domain tags",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Update an existing memory's content, weight, or domains.

    Content can be passed as an argument or piped via stdin.
    At least one of content or --weight must be provided.
    """
    # Resolve content from stdin if not provided as an argument
    if content is None and not sys.stdin.isatty():
        content = sys.stdin.read().strip() or None

    if content is None and weight is None and not domains:
        handle_error(
            "missing_input",
            "Provide at least one of: content, --weight, or --domain.",
            output, EXIT_CLIENT_ERROR,
        )

    if content is not None and not content:
        handle_error("empty_content", "Content cannot be empty.", output, EXIT_CLIENT_ERROR)

    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.update(
                memory_id,
                content=content,
                weight=weight,
                project_id=_project_id,
                domains=domains or None,
            )

    memory = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(memory.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Memory updated:[/green] {memory.id}")  # noqa: T201
    console.print(  # noqa: T201
        f"  Scope: {memory.scope} | Weight: {memory.weight:.2f} | "
        f"Version: {memory.version}"
    )


@app.command()
def history(
    memory_id: str = typer.Argument(..., help="Memory UUID"),
    max_versions: int = typer.Option(20, "--max", "-n", help="Maximum versions to show"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Show version history for a memory."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.get_history(
                memory_id, max_versions=max_versions,
                project_id=_project_id,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    if not result.versions:
        console.print("[dim]No version history found.[/dim]")  # noqa: T201
        return

    table = Table(title=f"History: {memory_id[:12]}...")
    table.add_column("Version", justify="right")
    table.add_column("Current", justify="center")
    table.add_column("Created", style="dim")
    table.add_column("Stub", max_width=60)

    for v in result.versions:
        current = "[green]Yes[/green]" if v.is_current else ""
        created = str(v.created_at)[:19] if v.created_at else "-"
        table.add_row(
            f"v{v.version}",
            current,
            created,
            (v.stub or v.content)[:60],
        )

    console.print(table)  # noqa: T201
    if result.has_more:
        console.print(  # noqa: T201
            f"[dim]Showing {len(result.versions)} of {result.total_versions} versions[/dim]"
        )


# ── promote / graduate / checkpoint ───────────────────────────────────────────


@app.command()
def promote(
    memory_id: str = typer.Argument(..., help="Memory UUID to promote"),
    target_scope: str = typer.Argument(
        ..., help="Target scope: project, organizational, or enterprise",
    ),
    target_scope_id: str | None = typer.Option(
        None, "--target-scope-id", help="Scope ID (e.g., project ID for project scope)",
    ),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Promote a memory to a broader scope."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.promote(
                memory_id, target_scope,
                target_scope_id=target_scope_id,
                project_id=_project_id,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Promoted:[/green] {result.id}")  # noqa: T201
    console.print(f"  Scope: {result.scope} | Content type: {result.content_type}")  # noqa: T201
    console.print(f"  Source: {memory_id[:12]}...")  # noqa: T201


@app.command()
def graduate(
    memory_id: str = typer.Argument(..., help="Memory UUID to graduate"),
    evidence: str | None = typer.Option(
        None, "--evidence", "-e", help="Evidence text to attach",
    ),
    reviewer_note: str | None = typer.Option(
        None, "--reviewer-note", help="Note explaining the graduation",
    ),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Graduate an experiential memory to knowledge status."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.graduate(
                memory_id,
                evidence=evidence,
                reviewer_note=reviewer_note,
                project_id=_project_id,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Graduated:[/green] {result.id}")  # noqa: T201
    console.print(f"  Content type: {result.content_type} | Scope: {result.scope}")  # noqa: T201
    console.print(f"  Source: {memory_id[:12]}...")  # noqa: T201
    if evidence:
        console.print("  Evidence branch attached.")  # noqa: T201


@app.command()
def checkpoint(
    workflow_name: str = typer.Argument(..., help="Workflow identifier"),
    state: str | None = typer.Option(
        None, "--state", help="JSON state to persist (omit to read current state)",
    ),
    scope: str = typer.Option("user", "--scope", "-s", help="Scope: user (default) or project"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID (required for project scope)",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Read or write durable checkpoint state for a workflow."""
    import json as json_mod

    state_dict = None
    if state is not None:
        try:
            state_dict = json_mod.loads(state)
        except json_mod.JSONDecodeError as exc:
            handle_error(
                "invalid_json",
                f"--state must be valid JSON: {exc}",
                output, EXIT_CLIENT_ERROR,
            )

    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.checkpoint(
                workflow_name,
                state=state_dict,
                scope=scope,
                project_id=_project_id,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result)
        return
    if output == OutputFormat.quiet:
        return

    wf = result.get("workflow_name", workflow_name)
    current_state = result.get("state")
    if state_dict is not None:
        verb = "Created" if result.get("created") else "Updated"
        console.print(f"[green]{verb} checkpoint:[/green] {wf}")  # noqa: T201
    else:
        if current_state is None:
            console.print(f"[dim]No checkpoint found for workflow '{wf}'.[/dim]")  # noqa: T201
            return
        console.print(f"[bold]Checkpoint:[/bold] {wf}")  # noqa: T201

    console.print(f"  State: {json_mod.dumps(current_state, indent=2)}")  # noqa: T201


# ── memoryhub config init / regenerate ───────────────────────────────────────


_SHAPE_PROMPT = """\
What's this project's typical session shape?
  1) One topic per session, narrow scope (focused)
  2) Multiple topics per session, broad context needed (broad)
  3) Sessions evolve — start narrow, may pivot (adaptive)\
"""

_PATTERN_PROMPT = """\
How should memories load?
  1) Eager — load at session start (best for broad)
  2) Lazy — load after first user turn (best for focused)
  3) Lazy + rebias on pivot (best for adaptive)
  4) Just-in-time — never preload, search on demand\
"""

_FOCUS_PROMPT = """\
How should session focus be inferred?
  1) Declared — agent will ask
  2) Inferred from working directory
  3) Inferred from first user turn
  4) Auto (try inference, fall back to ask)\
"""

_CONTRADICTION_BLURBS: dict[str, str] = {
    "focused": """\
Cross-domain contradiction detection:
  Focused sessions load only memories matching the session topic. If you
  make a decision that contradicts a memory from a different topic, the
  agent won't catch it. Enable this to load all domains (more tokens,
  broader coverage).""",
    "adaptive": """\
Cross-domain contradiction detection:
  Adaptive sessions load memories for the current topic and add more on
  pivot, but memories from unvisited topics aren't checked. Enable this
  to also load all domains at session start (more tokens, broader
  coverage).""",
}


_SHAPE_BY_INDEX: dict[int, SessionShape] = {1: "focused", 2: "broad", 3: "adaptive"}
_PATTERN_BY_INDEX: dict[int, LoadingPattern] = {
    1: "eager",
    2: "lazy",
    3: "lazy_with_rebias",
    4: "jit",
}
_FOCUS_BY_INDEX = {1: "declared", 2: "directory", 3: "first_turn", 4: "auto"}


def _prompt_choice(prompt_text: str, choices: dict, default: int) -> int:
    """Prompt for an integer in `choices`, defaulting to `default`."""
    while True:
        console.print(prompt_text)  # noqa: T201
        raw = typer.prompt(f"Choice [{default}]", default=str(default), show_default=False)
        try:
            value = int(raw)
        except ValueError:
            err_console.print(f"[red]Not a number: {raw}[/red]")  # noqa: T201
            continue
        if value in choices:
            return value
        err_console.print(  # noqa: T201
            f"[red]Pick one of: {', '.join(str(k) for k in choices)}[/red]"
        )


@config_app.command("init")
def config_init(
    project_dir: Path = typer.Option(
        Path("."),
        "--dir",
        "-d",
        help="Project directory (defaults to cwd).",
        file_okay=False,
    ),
    force: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Overwrite existing .memoryhub.yaml or generated rule file.",
    ),
    project: str | None = typer.Option(
        None,
        "--project",
        "-p",
        help="Project identifier for project-scoped memories.",
    ),
    non_interactive: bool = typer.Option(
        False,
        "--non-interactive",
        help="Use defaults for all prompts, skip interactive setup.",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
    instruction_format: str = typer.Option(
        "claude-code",
        "--format",
        help="Instruction format: claude-code, system-prompt, agents-md, ogx, raw",
    ),
    record_trajectories: bool = typer.Option(
        False,
        "--record-trajectories",
        help=(
            "Also install Claude Code hooks that record prompts, tool calls/results and "
            "final replies into a MemoryHub thread per session, for procedural extraction "
            "(#554). Off by default: tool output leaves the machine (secret-shaped strings "
            "are redacted)."
        ),
    ),
):
    """Walk through project setup and write `.memoryhub.yaml` + the
    generated `.claude/rules/memoryhub-loading.md` rule file."""
    project_dir = project_dir.resolve()
    console.print(f"[bold]Configuring MemoryHub for[/bold] {project_dir}\n")  # noqa: T201

    if non_interactive:
        shape: SessionShape = "focused"
        pattern: LoadingPattern = "lazy"
        focus_source: FocusSource = "auto"
        keep_contradictions = False
        campaigns: list[str] = []
    else:
        shape_idx = _prompt_choice(_SHAPE_PROMPT, _SHAPE_BY_INDEX, default=1)
        shape = _SHAPE_BY_INDEX[shape_idx]

        suggested_pattern = suggest_pattern(shape)
        pattern_default = next(
            i for i, p in _PATTERN_BY_INDEX.items() if p == suggested_pattern
        )
        pattern_idx = _prompt_choice(_PATTERN_PROMPT, _PATTERN_BY_INDEX, default=pattern_default)
        pattern = _PATTERN_BY_INDEX[pattern_idx]

        focus_idx = _prompt_choice(_FOCUS_PROMPT, _FOCUS_BY_INDEX, default=4)
        focus_source = _FOCUS_BY_INDEX[focus_idx]

        if shape == "broad":
            # Broad mode already loads everything — contradiction detection
            # is comprehensive by default.
            keep_contradictions = True
        else:
            blurb = _CONTRADICTION_BLURBS.get(shape, _CONTRADICTION_BLURBS["focused"])
            console.print(f"\n{blurb}\n")  # noqa: T201
            keep_contradictions = typer.confirm(
                "Enable cross-domain contradiction detection?",
                default=False,
            )

        # ── Campaign enrollment ──
        console.print(  # noqa: T201
            "\n[bold]Campaign enrollment[/bold]\n"
            "  Campaigns enable cross-project knowledge sharing. If this\n"
            "  project is part of a coordinated effort (e.g., a modernization\n"
            "  initiative), enter the campaign names. Skip if none."
        )
        campaigns_raw = typer.prompt(
            "Campaigns (comma-separated, or Enter to skip)",
            default="",
            show_default=False,
        )
        campaigns = (
            [c.strip() for c in campaigns_raw.split(",") if c.strip()]
            if campaigns_raw
            else []
        )

    choices = InitChoices(
        session_shape=shape,
        pattern=pattern,
        focus_source=focus_source,
        cross_domain_contradiction_detection=keep_contradictions,
        campaigns=campaigns,
        project_id=project,
    )
    config = build_project_config(choices)

    # Validate instruction_format early.
    valid_formats = ("claude-code", "system-prompt", "agents-md", "ogx", "raw")
    if instruction_format not in valid_formats:
        handle_error(
            "invalid_format",
            f"Unknown format {instruction_format!r}. Choose from: {', '.join(valid_formats)}",
            output,
            EXIT_CLIENT_ERROR,
        )

    try:
        result = write_init_files(
            config,
            project_dir,
            overwrite=force,
            instruction_format=instruction_format,  # type: ignore[arg-type]
        )
    except FileExistsError as exc:
        handle_error("file_exists", str(exc), output, EXIT_CLIENT_ERROR)

    record_hook_path = None
    if record_trajectories:
        from memoryhub_cli.project_config import merge_record_hooks, write_record_hook_script

        record_hook_path = write_record_hook_script(project_dir)
        merge_record_hooks(project_dir)

    if output == OutputFormat.json:
        json_success({
            "record_hook_path": str(record_hook_path) if record_hook_path else None,
            "yaml_path": str(result.yaml_path),
            "rule_path": str(result.rule_path) if result.rule_path else None,
            "hook_path": str(result.hook_path) if result.hook_path else None,
            "settings_path": str(result.settings_path) if result.settings_path else None,
            "legacy_backup": str(result.legacy_backup) if result.legacy_backup else None,
            "instruction_format": instruction_format,
        })
        return
    if output == OutputFormat.quiet:
        return

    # For non-claude-code formats, print instructions to stdout.
    if instruction_format != "claude-code":
        console.print(f"\n[green]Wrote {result.yaml_path}[/green]")  # noqa: T201
        console.print(  # noqa: T201
            f"\n[bold]Instructions ({instruction_format}):[/bold]\n"
        )
        print(render_instructions(config, instruction_format))  # noqa: T201
    else:
        console.print(f"\n[green]Wrote {result.yaml_path}[/green]")  # noqa: T201
        console.print(f"[green]Wrote {result.rule_path}[/green]")  # noqa: T201
        if result.hook_path:
            console.print(f"[green]Wrote {result.hook_path}[/green]")  # noqa: T201
        if result.settings_path:
            console.print(f"[green]Updated {result.settings_path}[/green]")  # noqa: T201
        if record_hook_path:
            console.print(  # noqa: T201
                f"[green]Wrote {record_hook_path}[/green] (trajectory recording enabled; "
                "mark outcomes with `memoryhub thread outcome success|failure|partial`)"
            )
        if result.legacy_backup is not None:
            console.print(  # noqa: T201
                f"[yellow]Backed up legacy rule to {result.legacy_backup}.[/yellow]\n"
                f"Review and delete the .bak when you're satisfied with the new rule."
            )

    # ── Summary ──
    mode_label = {"focused": "focused", "broad": "broad", "adaptive": "focused"}[shape]
    if shape == "adaptive":
        mode_explanation = f"mode={mode_label} + {pattern}"
    else:
        mode_explanation = f"mode={mode_label}"
    console.print("\n[bold]Summary[/bold]")  # noqa: T201
    console.print(f"  Session shape: {shape} ({mode_explanation})")  # noqa: T201
    console.print(f"  Loading: {pattern}")  # noqa: T201
    console.print(f"  Focus source: {focus_source}")  # noqa: T201
    cross = "on" if keep_contradictions else "off"
    console.print(f"  Cross-domain contradictions: {cross}")  # noqa: T201
    if campaigns:
        console.print(f"  Campaigns: {', '.join(campaigns)}")  # noqa: T201
    if project:
        console.print(f"  Project: {project}")  # noqa: T201

    # ── #153: API key check ──
    from memoryhub_cli.config import CREDENTIALS_FILE

    if CREDENTIALS_FILE.exists():
        console.print(f"\n[green]Credentials found at {CREDENTIALS_FILE}[/green]")  # noqa: T201
    elif (Path.home() / ".config" / "memoryhub" / "api-key").exists():
        console.print(  # noqa: T201
            "\n[yellow]Warning:[/yellow] Using legacy ~/.config/memoryhub/api-key\n"
            f"  The next deploy will migrate it to {CREDENTIALS_FILE} automatically."
        )
    else:
        console.print(  # noqa: T201
            f"\n[yellow]Warning:[/yellow] No credentials at {CREDENTIALS_FILE}\n"
            "  Create this file with your MemoryHub API key before using\n"
            "  the agent. Ask your administrator for a key."
        )

    # ── Server URL check ──
    existing_config = load_config()
    existing_url = existing_config.get("url", "")
    if existing_url:
        console.print(f"[green]Server URL configured:[/green] {existing_url}")  # noqa: T201
    elif non_interactive:
        env_url = get_server_url()
        if env_url:
            console.print(f"[green]Server URL (from env):[/green] {env_url}")  # noqa: T201
        else:
            console.print(  # noqa: T201
                "[yellow]Warning:[/yellow] No server URL configured.\n"
                "  Set MEMORYHUB_URL or add \"url\" to"
                " ~/.config/memoryhub/config.json."
            )
    else:
        console.print(  # noqa: T201
            "\n[yellow]Warning:[/yellow] No server URL configured.\n"
            "  The SessionStart hook and CLI commands need the MemoryHub\n"
            "  server URL. Set MEMORYHUB_URL env var or enter it now."
        )
        url_input = typer.prompt(
            "MemoryHub server URL (Enter to skip)",
            default="",
            show_default=False,
        )
        if url_input.strip():
            existing_config["url"] = url_input.strip()
            save_config(existing_config)
            console.print(  # noqa: T201
                "[green]URL saved to ~/.config/memoryhub/config.json[/green]"
            )


@config_app.command("regenerate")
def config_regenerate(
    project_dir: Path = typer.Option(
        Path("."),
        "--dir",
        "-d",
        help="Project directory (defaults to cwd).",
        file_okay=False,
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Re-render `.claude/rules/memoryhub-loading.md` from `.memoryhub.yaml`.

    Use this after editing the YAML by hand to refresh the rule file
    without running the interactive prompt again.
    """
    project_dir = project_dir.resolve()
    yaml_path = project_dir / CONFIG_FILENAME
    if not yaml_path.is_file():
        handle_error(
            "missing_config",
            f"No {CONFIG_FILENAME} in {project_dir}. "
            "Run 'memoryhub config init' first.",
            output,
            EXIT_CLIENT_ERROR,
        )

    try:
        config = load_project_config(yaml_path)
    except ConfigError as exc:
        handle_error("invalid_config", str(exc), output, EXIT_CLIENT_ERROR)

    result = rewrite_rule_file(config, project_dir)
    console.print(f"[green]Regenerated {result.rule_path}[/green]")  # noqa: T201
    if result.legacy_backup is not None:
        console.print(  # noqa: T201
            f"[yellow]Backed up legacy rule to {result.legacy_backup}.[/yellow]"
        )


# ── memoryhub graph ───────────────────────────────────────────────────────────


@graph_app.command("relate")
def graph_relate(
    source_id: str = typer.Argument(..., help="Source memory UUID"),
    target_id: str = typer.Argument(..., help="Target memory UUID"),
    relationship_type: str = typer.Argument(
        ...,
        help=(
            "Relationship type: derived_from, supersedes, conflicts_with, "
            "related_to, precedes, requires, alternative_to"
        ),
    ),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Create a directed relationship between two memories."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.create_relationship(
                source_id, target_id, relationship_type,
                project_id=_project_id,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(  # noqa: T201
        f"[green]Relationship created:[/green] "
        f"{source_id[:12]} --[{relationship_type}]--> {target_id[:12]}"
    )


@graph_app.command("list")
def graph_list(
    node_id: str = typer.Argument(..., help="Memory UUID to query relationships for"),
    rel_type: str | None = typer.Option(
        None, "--type", "-t", help="Filter by relationship type",
    ),
    direction: str = typer.Option(
        "both", "--direction", "-d",
        help="Relationship direction: both (default), outgoing, incoming",
    ),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """List relationships for a memory node."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.get_relationships(
                node_id,
                relationship_type=rel_type,
                direction=direction,
                project_id=_project_id,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    if not result.relationships:
        console.print("[dim]No relationships found.[/dim]")  # noqa: T201
        return

    table = Table(title=f"Relationships: {node_id[:12]}...")
    table.add_column("Direction", justify="center")
    table.add_column("Related ID", style="dim", max_width=12)
    table.add_column("Type", style="cyan")
    table.add_column("Created", style="dim")

    for rel in result.relationships:
        if str(rel.source_id) == node_id:
            dir_arrow = "→"
            related = str(rel.target_id)[:12]
        else:
            dir_arrow = "←"
            related = str(rel.source_id)[:12]
        created = str(rel.created_at)[:19] if getattr(rel, "created_at", None) else "-"
        table.add_row(dir_arrow, related, rel.relationship_type, created)

    console.print(table)  # noqa: T201


@graph_app.command("guidance")
def graph_guidance(
    node_id: str = typer.Argument(..., help="Current procedural step UUID"),
    max_hops: int = typer.Option(
        2, "--max-hops", help="Neighborhood size in edges. Default 2, cap 5.",
    ),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Localized guidance for one procedural step, plus the neighborhood the model saw."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.get_guidance(
                node_id, max_hops=max_hops, project_id=_project_id,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(result.guidance_text)  # noqa: T201
    console.print(f"[dim]hop_count={result.hop_count}[/dim]")  # noqa: T201
    if result.omitted_count:
        console.print(f"[dim]omitted_count={result.omitted_count}[/dim]")  # noqa: T201


@graph_app.command("similar")
def graph_similar(
    memory_id: str = typer.Argument(..., help="Memory UUID to find similar memories for"),
    threshold: float = typer.Option(
        0.80, "--threshold", help="Minimum cosine similarity score",
    ),
    max_results: int = typer.Option(10, "--max", "-n", help="Maximum results"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Find memories semantically similar to a given memory."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.get_similar(
                memory_id,
                threshold=threshold,
                max_results=max_results,
                project_id=_project_id,
            )

    results = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success([m.model_dump() for m in results])
        return
    if output == OutputFormat.quiet:
        return

    if not results:
        console.print("[dim]No similar memories found.[/dim]")  # noqa: T201
        return

    table = Table(title=f"Similar to: {memory_id[:12]}...")
    table.add_column("ID", style="dim", max_width=12)
    table.add_column("Score", justify="right")
    table.add_column("Scope", style="cyan")
    table.add_column("Stub", max_width=60)

    for mem in results:
        score = f"{mem.relevance_score:.3f}" if getattr(mem, "relevance_score", None) else "-"
        table.add_row(
            str(mem.id)[:12],
            score,
            mem.scope,
            (mem.stub or mem.content)[:60],
        )

    console.print(table)  # noqa: T201


# ── memoryhub curation ────────────────────────────────────────────────────────


@curation_app.command("report")
def curation_report(
    memory_id: str = typer.Argument(..., help="Memory UUID with contradicting behavior"),
    observed_behavior: str = typer.Argument(..., help="Description of the observed behavior"),
    confidence: float = typer.Option(
        0.7, "--confidence", "-c", help="Confidence in the contradiction report (0.0-1.0)",
    ),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Report a contradiction between a stored memory and observed behavior."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.report_contradiction(
                memory_id, observed_behavior,
                confidence=confidence,
                project_id=_project_id,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    triggered = "Yes" if result.revision_triggered else "No"
    console.print(f"[green]Contradiction reported for[/green] {memory_id[:12]}")  # noqa: T201
    console.print(f"  Count: {result.contradiction_count} / {result.threshold} threshold")  # noqa: T201
    console.print(f"  Revision triggered: {triggered}")  # noqa: T201


@curation_app.command("resolve")
def curation_resolve(
    contradiction_id: str = typer.Argument(..., help="Contradiction UUID to resolve"),
    action: str = typer.Option(
        ..., "--action", "-a",
        help="Resolution action: accept_new, keep_old, mark_both_invalid, manual_merge",
    ),
    note: str | None = typer.Option(None, "--note", help="Optional resolution note"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Resolve a reported contradiction."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.resolve_contradiction(
                contradiction_id, action,
                resolution_note=note,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result)
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Contradiction {contradiction_id[:12]} resolved:[/green] {action}")  # noqa: T201


@curation_app.command("rule")
def curation_rule(
    name: str = typer.Argument(..., help="Rule name"),
    tier: str = typer.Option(
        "embedding", "--tier", help="Rule tier: embedding or regex",
    ),
    action: str = typer.Option(
        "flag", "--action", "-a",
        help="Action: flag, block, quarantine, etc.",
    ),
    threshold: float | None = typer.Option(
        None, "--threshold", help="Similarity threshold (for embedding tier)",
    ),
    scope_filter: str | None = typer.Option(
        None, "--scope-filter", help="Scope filter",
    ),
    enabled: bool = typer.Option(True, "--enabled/--disabled", help="Enable or disable the rule"),
    priority: int = typer.Option(10, "--priority", help="Rule priority"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Create or update a curation rule."""
    client = _get_client(output)

    config: dict | None = {"threshold": threshold} if threshold is not None else None

    async def _do():
        async with client:
            return await client.set_curation_rule(
                name,
                tier=tier,
                action=action,
                config=config,
                scope_filter=scope_filter,
                enabled=enabled,
                priority=priority,
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    verb = "updated" if result.updated else "created"
    rule = result.rule
    enabled_label = "enabled" if rule.enabled else "disabled"
    console.print(f"[green]Rule {verb}:[/green] {name}")  # noqa: T201
    console.print(  # noqa: T201
        f"  Tier: {rule.tier} | Action: {rule.action} | "
        f"Priority: {rule.priority} | {enabled_label}"
    )


# ── memoryhub project ─────────────────────────────────────────────────────────


@project_app.command("list")
def project_list(
    filter: str = typer.Option("mine", "--filter", "-f", help='"mine" (default) or "all"'),  # noqa: A002
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """List projects you belong to (or all projects with --filter all)."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.list_projects(filter=filter)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result)
        return
    if output == OutputFormat.quiet:
        return

    projects = result.get("projects", [])
    if not projects:
        console.print("[dim]No projects found.[/dim]")  # noqa: T201
        return

    table = Table(title="Projects")
    table.add_column("Name", style="bold")
    table.add_column("Description")
    table.add_column("Members", justify="right")
    table.add_column("Policy", style="cyan")

    for proj in projects:
        name = proj.get("name", "")
        description = proj.get("description") or ""
        if len(description) > 40:
            description = description[:37] + "..."
        members = proj.get("members", [])
        member_count = proj.get("member_count", len(members) if isinstance(members, list) else 0)
        invite_only = proj.get("invite_only", False)
        policy = "invite-only" if invite_only else "open"
        table.add_row(name, description, str(member_count), policy)

    console.print(table)  # noqa: T201


@project_app.command("create")
def project_create(
    name: str = typer.Argument(..., help="Project name"),
    description: str | None = typer.Option(None, "--description", help="Optional description"),
    invite_only: bool = typer.Option(
        False, "--invite-only", help="Restrict membership to invites",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Create a new project."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.create_project(
                name, description=description, invite_only=invite_only
            )

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result)
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Project created:[/green] {name}")  # noqa: T201
    if description:
        console.print(f"  Description: {description}")  # noqa: T201
    policy = "invite-only" if invite_only else "open"
    console.print(f"  Policy: {policy}")  # noqa: T201


@project_app.command("add-member")
def project_add_member(
    project_name: str = typer.Argument(..., help="Project name"),
    user_id: str = typer.Argument(..., help="User ID to add"),
    role: str = typer.Option("member", "--role", "-r", help='"member" (default) or "admin"'),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Add a member to a project."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.add_project_member(project_name, user_id, role=role)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result)
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Added[/green] {user_id} to {project_name} as {role}")  # noqa: T201


@project_app.command("remove-member")
def project_remove_member(
    project_name: str = typer.Argument(..., help="Project name"),
    user_id: str = typer.Argument(..., help="User ID to remove"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Remove a member from a project."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.remove_project_member(project_name, user_id)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result)
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Removed[/green] {user_id} from {project_name}")  # noqa: T201


@project_app.command("describe")
def project_describe(
    project_name: str = typer.Argument(..., help="Project name"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Show project details, members, and memory count."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.describe_project(project_name)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result)
        return
    if output == OutputFormat.quiet:
        return

    proj = result.get("project", {})
    console.print(f"[bold]{proj.get('name', project_name)}[/bold]")  # noqa: T201
    if proj.get("description"):
        console.print(f"  {proj['description']}")  # noqa: T201
    policy = "invite-only" if proj.get("invite_only") else "open"
    console.print(f"  Policy: {policy} | Memories: {proj.get('memory_count', 0)}")  # noqa: T201
    if proj.get("created_by"):
        created = str(proj.get("created_at", ""))[:19]
        console.print(f"  Created by {proj['created_by']} on {created}")  # noqa: T201

    members = result.get("members", [])
    if members:
        console.print()  # noqa: T201
        table = Table(title="Members")
        table.add_column("User", style="bold")
        table.add_column("Role", style="cyan")
        table.add_column("Joined", style="dim")
        for m in members:
            joined = str(m.get("joined_at", ""))[:19] if m.get("joined_at") else "-"
            table.add_row(m.get("user_id", ""), m.get("role", ""), joined)
        console.print(table)  # noqa: T201
    else:
        console.print("\n[dim]No members.[/dim]")  # noqa: T201


# ── memoryhub session ─────────────────────────────────────────────────────────


@session_app.command("status")
def session_status(
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Show current session info: user, scopes, expiry, and project memberships."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.get_session()

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result)
        return
    if output == OutputFormat.quiet:
        return

    user_id = result.get("user_id", "-")
    name = result.get("name", "")
    scopes = result.get("scopes", [])
    expires_at = result.get("expires_at", "-")
    projects = [
        p.get("project_id", p) if isinstance(p, dict) else p
        for p in result.get("projects", [])
    ]

    # Persist user_id so load-persona.sh can auto-detect it.
    if user_id and user_id != "-":
        try:
            import os

            from memoryhub_cli.config import (
                MEMORYHUB_CONTEXT_ENV,
                read_credentials_section,
                write_credentials_section,
            )
            section = os.environ.get(MEMORYHUB_CONTEXT_ENV, "").strip() or "default"
            creds = read_credentials_section() or {}
            if creds.get("api_key") and creds.get("user_id") != user_id:
                write_credentials_section(section, creds["api_key"], creds.get("url"), user_id)
        except Exception:
            pass  # Never block session status display for credential persistence

    console.print(f"Session: {user_id} ({name})")  # noqa: T201
    console.print(f"  Scopes: {', '.join(scopes) if scopes else '-'}")  # noqa: T201
    console.print(f"  Expires: {expires_at}")  # noqa: T201
    console.print(f"  Projects: {', '.join(projects) if projects else '-'}")  # noqa: T201


@session_app.command("focus")
def session_focus(
    focus_text: str = typer.Argument(..., help="Short topic description for this session"),
    project: str = typer.Option(..., "--project", "-p", help="Project identifier"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Set the focus topic for the current session."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.set_session_focus(focus_text, project)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result)
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"Focus set: {focus_text} (project: {project})")  # noqa: T201


@session_app.command("focus-history")
def session_focus_history(
    project: str = typer.Argument(..., help="Project identifier"),
    start: str | None = typer.Option(None, "--start", help="Start date YYYY-MM-DD"),
    end: str | None = typer.Option(None, "--end", help="End date YYYY-MM-DD"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Show focus topic history for a project."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.get_focus_history(project, start_date=start, end_date=end)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result)
        return
    if output == OutputFormat.quiet:
        return

    histogram = result.get("histogram", [])
    total = result.get("total_sessions", 0)

    if not histogram:
        console.print("[dim]No focus history found.[/dim]")  # noqa: T201
    else:
        table = Table(title=f"Focus History: {project}")
        table.add_column("Focus", style="cyan")
        table.add_column("Count", justify="right")

        for entry in histogram:
            table.add_row(entry.get("focus", "-"), str(entry.get("count", 0)))

        console.print(table)  # noqa: T201

    console.print(f"[dim]Total sessions: {total}[/dim]")  # noqa: T201


# ── Entity management commands ─────────────────────────────────────────────────


@entity_app.command("list")
def entity_list(
    entity_type: str | None = typer.Option(
        None,
        "--type",
        "-t",
        help="Filter by entity type (person, object, location, event, organization)",
    ),
    limit: int = typer.Option(50, "--limit", "-n", help="Maximum entities to return"),
    offset: int = typer.Option(0, "--offset", help="Pagination offset"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """List extracted entities ordered by mention count."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.list_entities(
                entity_type=entity_type,
                limit=limit,
                offset=offset,
                project_id=_project_id,
            )

    result = _run_command(_do(), output)
    if result is None:
        return

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    if not result.entities:
        console.print("[dim]No entities found.[/dim]")  # noqa: T201
        return

    table = Table(title=f"Entities ({result.total} total)")
    table.add_column("Name", style="cyan")
    table.add_column("Type")
    table.add_column("Mentions", justify="right")
    table.add_column("Aliases", style="dim")
    table.add_column("ID", style="dim")

    for ent in result.entities:
        aliases = ", ".join(ent.aliases) if ent.aliases else "-"
        table.add_row(
            ent.content,
            ent.entity_type or "-",
            str(ent.mentions_count),
            aliases,
            ent.id,
        )

    console.print(table)  # noqa: T201
    if result.has_more:
        shown_range = f"{result.offset + 1}-{result.offset + len(result.entities)}"
        console.print(  # noqa: T201
            f"[dim]Showing {shown_range} of {result.total}. Use --offset to paginate.[/dim]"
        )


@entity_app.command("merge")
def entity_merge(
    source_id: str = typer.Argument(..., help="ID of the entity to merge away (will be deleted)"),
    target_id: str = typer.Argument(..., help="ID of the surviving entity"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Merge one entity into another, reassigning all mention relationships."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.merge_entities(
                source_id, target_id, project_id=_project_id,
            )

    result = _run_command(_do(), output)
    if result is None:
        return

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Merged:[/green] {result.message}")  # noqa: T201
    surviving = result.surviving_entity
    ent_content = surviving.get("content", "?")
    ent_id = surviving.get("id", "?")
    console.print(f"  Surviving entity: {ent_content} ({ent_id})")  # noqa: T201
    console.print(f"  Reassigned mentions: {result.reassigned_mentions}")  # noqa: T201
    if result.skipped_duplicates > 0:
        console.print(f"  Skipped duplicates: {result.skipped_duplicates}")  # noqa: T201
    aliases = surviving.get("aliases", [])
    if aliases:
        console.print(f"  Aliases: {', '.join(aliases)}")  # noqa: T201


@entity_app.command("rename")
def entity_rename(
    entity_id: str = typer.Argument(..., help="ID of the entity to rename"),
    new_name: str = typer.Argument(..., help="New canonical name for the entity"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID for campaign access",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Rename an entity's canonical name (old name preserved as alias)."""
    client = _get_client(output)
    _project_id = project_id or _get_project_id_default()

    async def _do():
        async with client:
            return await client.rename_entity(
                entity_id, new_name, project_id=_project_id,
            )

    result = _run_command(_do(), output)
    if result is None:
        return

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    entity = result.entity
    new_content = entity.get("content", new_name)
    console.print(f"[green]Renamed:[/green] '{result.old_name}' -> '{new_content}'")  # noqa: T201
    console.print(f"  Entity ID: {entity.get('id', entity_id)}")  # noqa: T201
    console.print(f"  Type: {entity.get('entity_type', '?')}")  # noqa: T201
    aliases = entity.get("aliases", [])
    if aliases:
        console.print(f"  Aliases: {', '.join(aliases)}")  # noqa: T201


# ── memoryhub thread ──────────────────────────────────────────────────────────


@thread_app.command("create")
def thread_create(
    scope: str = typer.Argument(..., help="Thread scope: user, project, etc."),
    title: str | None = typer.Option(None, "--title", "-t", help="Thread title"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Create a new conversation thread."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.create_thread(scope, title=title)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Thread created:[/green] {result.id}")  # noqa: T201
    console.print(f"  Scope: {result.scope}")  # noqa: T201
    if result.title:
        console.print(f"  Title: {result.title}")  # noqa: T201
    console.print(f"  Status: {result.status}")  # noqa: T201


@thread_app.command("append")
def thread_append(
    thread_id: str = typer.Argument(..., help="Thread UUID"),
    role: str = typer.Option(..., "--role", "-r", help="Message role: user, assistant, system"),
    content: str = typer.Option(..., "--content", "-c", help="Message content"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Append a message to a conversation thread."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.append_message(thread_id, role, content)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Message appended:[/green] {result.id}")  # noqa: T201
    console.print(f"  Thread: {result.thread_id}")  # noqa: T201
    console.print(f"  Role: {result.role}")  # noqa: T201
    console.print(f"  Sequence: {result.sequence_number}")  # noqa: T201


@thread_app.command("record")
def thread_record(
    project_id: str | None = typer.Option(
        None, "--project-id", "-p",
        help=(
            "Record into a project-scoped thread "
            "(default: .memoryhub.yaml project, else user scope)"
        ),
    ),
    max_chars: int = typer.Option(
        16000, "--max-chars", help="Clip each message to this many characters",
    ),
):
    """Record a Claude Code hook event into this session's thread (#554).

    Reads the hook's JSON payload on stdin (UserPromptSubmit, PostToolUse,
    PostToolUseFailure, Stop) and appends it to a thread bound to the
    session, creating the thread on first use. Secret-shaped strings are
    redacted and long tool output is clipped before anything is sent.
    Installed by `memoryhub config init --record-trajectories`. Set
    MEMORYHUB_RECORD_TRAJECTORY=0 to pause recording.

    Always exits 0 so it can never block the host.
    """
    from memoryhub_cli.trajectory import locked_state, messages_from_hook_payload

    paused = os.environ.get("MEMORYHUB_RECORD_TRAJECTORY", "1").strip().lower()
    if paused in ("0", "false", "no", "off"):
        raise typer.Exit(0)
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, ValueError):
        raise typer.Exit(0) from None
    if not isinstance(payload, dict) or not payload.get("session_id"):
        raise typer.Exit(0)
    messages = messages_from_hook_payload(payload, max_chars=max_chars)
    if not messages:
        raise typer.Exit(0)

    _project_id = project_id or _get_project_id_default()
    try:
        client = _get_client(OutputFormat.quiet)

        async def _do():
            async with client:
                with locked_state(str(payload["session_id"])) as state:
                    if state.thread_id is None:
                        created = await client.create_thread(
                            "project" if _project_id else "user",
                            scope_id=_project_id,
                            title=f"Claude Code session {str(payload['session_id'])[:12]}",
                            metadata={
                                "host": "claude-code",
                                "host_session_id": payload["session_id"],
                            },
                        )
                        state.thread_id = str(created.id)
                        state.project_dir = payload.get("cwd") or os.getcwd()
                    for message in messages:
                        await client.append_message(
                            state.thread_id, message.role, message.content,
                            tool_call_id=message.tool_call_id, metadata=message.metadata,
                        )

        asyncio.run(_do())
    except (SystemExit, Exception) as exc:
        print(f"memoryhub thread record: {type(exc).__name__}: {exc}", file=sys.stderr)  # noqa: T201
    raise typer.Exit(0)


@thread_app.command("outcome")
def thread_outcome(
    result: str = typer.Argument(..., help="success, failure or partial"),
    thread_id: str | None = typer.Option(
        None, "--thread", "-t",
        help="Thread UUID (default: the latest recorded session in this directory)",
    ),
    note: str | None = typer.Option(None, "--note", "-n", help="Optional one-line note"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Mark how a recorded session ended (#554).

    Appends an explicit outcome marker (message metadata ``outcome``) that
    the procedural extraction pass treats as strong evidence, instead of
    inferring the outcome from the transcript.
    """
    from memoryhub_cli.trajectory import latest_thread_for, outcome_message

    try:
        message = outcome_message(result, note)
    except ValueError as exc:
        handle_error("invalid_argument", str(exc), output, EXIT_CLIENT_ERROR)
    target = thread_id or latest_thread_for(os.getcwd())
    if not target:
        handle_error(
            "not_found",
            "No recorded session found for this directory. Pass --thread <uuid>.",
            output, EXIT_CLIENT_ERROR,
        )
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.append_message(
                target, message.role, message.content, metadata=message.metadata,
            )

    appended = _run_command(_do(), output)
    if output == OutputFormat.json:
        json_success({"thread_id": target, "outcome": result, "message_id": str(appended.id)})
        return
    if output == OutputFormat.quiet:
        return
    console.print(f"[green]Outcome recorded:[/green] {result} on thread {target}")  # noqa: T201


@thread_app.command("get")
def thread_get(
    thread_id: str = typer.Argument(..., help="Thread UUID"),
    limit: int = typer.Option(50, "--limit", "-l", help="Max messages"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Retrieve a thread with its messages."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.get_thread(thread_id, limit=limit)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[bold]Thread:[/bold] {result.thread.id}")  # noqa: T201
    console.print(f"  Scope: {result.thread.scope} | Status: {result.thread.status}")  # noqa: T201
    if result.thread.title:
        console.print(f"  Title: {result.thread.title}")  # noqa: T201
    console.print(f"  Messages: {result.total_messages}")  # noqa: T201

    if not result.messages:
        console.print("\n[dim]No messages.[/dim]")  # noqa: T201
        return

    console.print()  # noqa: T201
    table = Table(title="Messages")
    table.add_column("Seq", justify="right")
    table.add_column("Role", style="cyan")
    table.add_column("Content", max_width=80)
    table.add_column("Created", style="dim")

    for msg in result.messages:
        content = (msg.content or msg.summary or "")[:80]
        created = str(msg.created_at)[:19] if msg.created_at else "-"
        table.add_row(
            str(msg.sequence_number),
            msg.role,
            content,
            created,
        )

    console.print(table)  # noqa: T201


@thread_app.command("list")
def thread_list(
    scope: str | None = typer.Option(None, "--scope", "-s", help="Filter by scope"),
    status: str = typer.Option("active", "--status", help="Filter by status"),
    limit: int = typer.Option(20, "--limit", "-l", help="Max threads"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """List conversation threads."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.list_threads(scope=scope, status=status, limit=limit)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    if not result.threads:
        console.print("[dim]No threads found.[/dim]")  # noqa: T201
        return

    table = Table(title="Threads")
    table.add_column("ID", style="cyan", max_width=36)
    table.add_column("Title")
    table.add_column("Scope")
    table.add_column("Status")
    table.add_column("Created")

    for thread in result.threads:
        title = thread.title or ""
        created = str(thread.created_at)[:19] if thread.created_at else "-"
        table.add_row(
            thread.id,
            title,
            thread.scope,
            thread.status,
            created,
        )

    console.print(table)  # noqa: T201
    if result.total > len(result.threads):
        console.print(f"[dim]Showing {len(result.threads)} of {result.total}[/dim]")  # noqa: T201


@thread_app.command("archive")
def thread_archive(
    thread_id: str = typer.Argument(..., help="Thread UUID"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Archive a conversation thread."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.archive_thread(thread_id)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Thread archived:[/green] {result.id}")  # noqa: T201
    console.print(f"  Status: {result.status}")  # noqa: T201


@thread_app.command("extract")
def thread_extract(
    thread_id: str = typer.Argument(..., help="Thread UUID"),
    model: str | None = typer.Option(None, "--model", help="Override extraction model"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Extract memories from a conversation thread."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.extract_thread(thread_id, model=model)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Extraction complete:[/green] {result.thread_id}")  # noqa: T201
    console.print(f"  Memories created: {result.memories_created}")  # noqa: T201
    if result.memories:
        console.print("\n[bold]Extracted memories:[/bold]")  # noqa: T201
        for mem in result.memories:
            console.print(f"  - {mem.id[:12]}... | {(mem.stub or mem.content)[:60]}")  # noqa: T201


@thread_app.command("fork")
def thread_fork(
    thread_id: str = typer.Argument(..., help="Source thread UUID"),
    from_sequence: int = typer.Option(
        ..., "--from-sequence", "-f", help="Fork point sequence number"
    ),
    title: str | None = typer.Option(None, "--title", "-t", help="New thread title"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Fork a thread from a specific message."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.fork_thread(thread_id, from_sequence, title=title)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Thread forked:[/green] {result.id}")  # noqa: T201
    console.print(f"  Parent: {result.parent_thread_id}")  # noqa: T201
    console.print(f"  Fork point: sequence {result.fork_point_sequence}")  # noqa: T201
    if result.title:
        console.print(f"  Title: {result.title}")  # noqa: T201


@thread_app.command("share")
def thread_share(
    thread_id: str = typer.Argument(..., help="Thread UUID"),
    grantee: str = typer.Option(..., "--grantee", "-g", help="Agent/user to share with"),
    access: str = typer.Option(..., "--access", "-a", help="Access level: read, write, admin"),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Share a thread with another agent or user."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.share_thread(thread_id, grantee, access)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Thread shared:[/green] {result.thread_id}")  # noqa: T201
    console.print(f"  Grantee: {result.grantee_id}")  # noqa: T201
    console.print(f"  Access: {result.access_level}")  # noqa: T201


@thread_app.command("delete")
def thread_delete(
    thread_id: str = typer.Argument(..., help="Thread UUID"),
    cascade: str | None = typer.Option(
        None, "--cascade", help="Cascade mode: delete, orphan, preserve"
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
):
    """Delete a conversation thread."""
    client = _get_client(output)

    async def _do():
        async with client:
            return await client.delete_thread(thread_id, cascade=cascade)

    result = _run_command(_do(), output)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    console.print(f"[green]Thread deleted:[/green] {result.id}")  # noqa: T201
    if result.messages_deleted:
        console.print(f"  Messages deleted: {result.messages_deleted}")  # noqa: T201
    if result.cascade_mode:
        console.print(f"  Cascade mode: {result.cascade_mode}")  # noqa: T201


@app.command()
def doctor(
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o", help="Output format: table, json, quiet",
    ),
    edition: DoctorEdition = typer.Option(
        DoctorEdition.auto,
        "--edition",
        help="Edition to check: auto, local, or cluster.",
    ),
    context: str | None = typer.Option(
        None,
        "--context",
        help="Named credentials context for a cluster check.",
    ),
):
    """Check MemoryHub health for an explicit or detected edition."""

    checks: dict[str, str | int | bool | None] = {}

    if context is not None and edition == DoctorEdition.local:
        message = (
            "--context applies only to cluster checks. Use --edition cluster with "
            "--context, or omit --context to use auto-detection."
        )
        if output == OutputFormat.json:
            payload = {
                "status": "error",
                "error": {"code": "invalid_context", "message": message},
            }
            print(json.dumps(payload), file=sys.stderr)  # noqa: T201
        else:
            err_console.print(
                f"Error (invalid_context): {message}", markup=False
            )
        raise typer.Exit(EXIT_CLIENT_ERROR)

    # An explicit context identifies a cluster target, even when the edition
    # option is omitted. Without either option, keep historical auto-detection.
    if edition == DoctorEdition.cluster or context is not None:
        _doctor_cluster(output, context=context)
        return

    # Auto mode retains the historical package-presence detection. Local mode
    # forces these checks and reports an actionable error when the extra is absent.
    try:
        import memoryhub_local  # noqa: F401
        local_installed = True
    except ImportError:
        local_installed = False

    if edition == DoctorEdition.local and not local_installed:
        message = (
            "Personal-edition diagnostics require memoryhub-local. "
            "Install it with: pip install 'memoryhub[local]'."
        )
        if output == OutputFormat.json:
            err_console.print_json(
                json.dumps({
                    "status": "error",
                    "error": {"code": "local_edition_unavailable", "message": message},
                })
            )
            raise typer.Exit(EXIT_CLIENT_ERROR)
        err_console.print(
            f"Error (local_edition_unavailable): {message}", markup=False
        )
        raise typer.Exit(EXIT_CLIENT_ERROR)

    if not local_installed:
        _doctor_cluster(output)
        return

    import sqlite3

    checks["edition"] = "personal"

    from memoryhub_local.database import get_default_db_path
    from memoryhub_local.embeddings.base import EMBEDDING_DIM
    from memoryhub_local.embeddings.onnx import (
        MODEL_DIR_NAME,
        get_default_model_dir,
        is_model_downloaded,
    )

    # Database
    db_path = get_default_db_path()
    checks["db_path"] = str(db_path)
    checks["db_exists"] = db_path.exists()
    if db_path.exists():
        checks["db_size_bytes"] = db_path.stat().st_size
        try:
            conn = sqlite3.connect(str(db_path))
            journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
            checks["wal_mode"] = journal == "wal"
            try:
                version_row = conn.execute(
                    "SELECT version_num FROM local_alembic_version LIMIT 1"
                ).fetchone()
                checks["alembic_version"] = version_row[0] if version_row else None
            except sqlite3.OperationalError:
                checks["alembic_version"] = "pre-alembic"
            node_count = conn.execute(
                "SELECT COUNT(*) FROM memory_nodes WHERE deleted_at IS NULL"
            ).fetchone()[0]
            checks["memory_count"] = node_count
            conn.close()
        except Exception as exc:
            checks["db_error"] = str(exc)
    else:
        checks["db_size_bytes"] = 0

    # Model
    model_dir = get_default_model_dir()
    checks["model_dir"] = str(model_dir)
    checks["model_downloaded"] = is_model_downloaded(model_dir)
    checks["model_name"] = MODEL_DIR_NAME
    checks["embedding_dim"] = EMBEDDING_DIM

    if output == OutputFormat.json:
        json_success(checks)
        return
    if output == OutputFormat.quiet:
        return

    # Render table output
    console.print("[bold]MemoryHub Doctor[/bold]\n")  # noqa: T201

    edition_color = "green" if checks["edition"] == "personal" else "cyan"
    console.print(f"  Edition:    [{edition_color}]{checks['edition']}[/{edition_color}]")  # noqa: T201

    if checks.get("db_exists"):
        size = checks.get("db_size_bytes", 0)
        if size < 1024:
            size_str = f"{size} B"
        elif size < 1024 * 1024:
            size_str = f"{size / 1024:.1f} KB"
        else:
            size_str = f"{size / (1024 * 1024):.1f} MB"
        console.print(f"  Database:   [green]{checks['db_path']}[/green] ({size_str})")  # noqa: T201
        wal = "[green]yes[/green]" if checks.get("wal_mode") else "[red]no[/red]"
        console.print(f"  WAL mode:   {wal}")  # noqa: T201
        alembic_v = checks.get("alembic_version", "none")
        console.print(f"  Migration:  {alembic_v}")  # noqa: T201
        console.print(f"  Memories:   {checks.get('memory_count', 0)}")  # noqa: T201
    else:
        console.print(f"  Database:   [yellow]not found[/yellow] ({checks['db_path']})")  # noqa: T201
        console.print("  [dim]Run 'memoryhub mcp' to create it.[/dim]")  # noqa: T201

    if checks.get("model_downloaded"):
        console.print(f"  Model:      [green]{checks['model_name']}[/green]")  # noqa: T201
    else:
        console.print(f"  Model:      [yellow]not downloaded[/yellow] ({checks['model_name']})")  # noqa: T201
        console.print("  [dim]Model downloads automatically on first 'memoryhub mcp' start.[/dim]")  # noqa: T201

    console.print(f"  Embed dim:  {checks['embedding_dim']}")  # noqa: T201

    if checks.get("db_error"):
        console.print(f"\n  [red]DB error: {checks['db_error']}[/red]")  # noqa: T201


def _doctor_session_details(
    session: object,
) -> tuple[dict[str, object], list[str]]:
    """Extract safe, useful diagnostics from the MCP session status response."""
    if not isinstance(session, dict):
        return {}, []

    details: dict[str, object] = {}
    for field in ("user_id", "name"):
        value = session.get(field)
        if isinstance(value, str) and value.strip():
            details[field] = value.strip()

    raw_scopes = session.get("scopes")
    scopes_reported = isinstance(raw_scopes, (list, tuple, set))
    scopes = sorted({
        scope.strip()
        for scope in raw_scopes
        if isinstance(scope, str) and scope.strip()
    }) if scopes_reported else []
    if scopes_reported:
        details["scopes"] = scopes
        can_read_user = "memory:read" in scopes or "memory:read:user" in scopes
        can_write_user = "memory:write" in scopes or "memory:write:user" in scopes
        details["user_scope_permissions"] = {
            "read": "granted" if can_read_user else "missing",
            "write": "granted" if can_write_user else "missing",
        }
    else:
        can_read_user = can_write_user = True
        details["scopes"] = None
        details["user_scope_permissions"] = {
            "read": "unreported",
            "write": "unreported",
        }

    missing_permissions = []
    if scopes_reported and not can_read_user:
        missing_permissions.append("user-scope read")
    if scopes_reported and not can_write_user:
        missing_permissions.append("user-scope write")

    expires_at = session.get("expires_at")
    if isinstance(expires_at, str) and expires_at.strip():
        details["expires_at"] = expires_at.strip()

    remaining = session.get("remaining_seconds")
    if not isinstance(remaining, (int, float)) or isinstance(remaining, bool):
        remaining = None
        if isinstance(expires_at, str):
            try:
                parsed_expiry = datetime.fromisoformat(
                    expires_at.strip().replace("Z", "+00:00")
                )
                if parsed_expiry.tzinfo is not None:
                    remaining = int(
                        (parsed_expiry - datetime.now(timezone.utc)).total_seconds()
                    )
            except ValueError:
                pass
    if remaining is not None:
        remaining = int(remaining)
    details["remaining_seconds"] = remaining
    details["near_expiry"] = (
        remaining is not None
        and 0 < remaining <= _DOCTOR_SESSION_EXPIRY_WARNING_SECONDS
    )

    projects = session.get("projects")
    if isinstance(projects, (list, tuple)):
        details["projects"] = sorted({
            project["project_id"].strip()
            for project in projects
            if isinstance(project, dict)
            and isinstance(project.get("project_id"), str)
            and project["project_id"].strip()
        })
    else:
        details["projects"] = None

    return details, missing_permissions


def _sanitize_doctor_endpoint(endpoint: object) -> str | None:
    """Return the endpoint's scheme, host, port, and path without URL secrets."""
    if not isinstance(endpoint, str) or not endpoint:
        return None
    try:
        parsed = urlsplit(endpoint)
        if not parsed.scheme or not parsed.hostname:
            return None
        hostname = parsed.hostname
        if ":" in hostname:
            hostname = f"[{hostname}]"
        if parsed.port is not None:
            hostname = f"{hostname}:{parsed.port}"
        return urlunsplit((parsed.scheme, hostname, parsed.path, "", ""))
    except ValueError:
        return None


def _doctor_cluster(
    output: OutputFormat,
    *,
    context: str | None = None,
) -> None:
    """Check a cluster connection using the configured CLI credentials."""
    from uuid import uuid4

    client = _get_client(output, context=context) if context is not None else _get_client(output)
    endpoint = _sanitize_doctor_endpoint(getattr(client, "_url", None))
    check_names = (
        "endpoint_reachable", "authenticated", "write", "search", "read", "delete",
    )
    checks: dict[str, dict[str, str]] = {
        name: {"status": "pending", "detail": "Not run."}
        for name in check_names
    }
    failure: dict[str, str | int] | None = None
    memory_id: str | None = None
    session_details: dict[str, object] | None = None
    content = f"[test] MemoryHub doctor smoke check {uuid4().hex}"

    def _set_check(name: str, status: str, detail: str) -> None:
        checks[name] = {"status": status, "detail": detail}

    def _skip_after(name: str, detail: str) -> None:
        start = check_names.index(name) + 1
        for skipped_name in check_names[start:]:
            if checks[skipped_name]["status"] == "pending":
                _set_check(skipped_name, "skipped", detail)

    def _record_failure(
        name: str,
        message: str,
        next_action: str,
        *,
        exc: Exception | None = None,
        code: str = "doctor_check_failed",
        exit_code: int = EXIT_SERVER_ERROR,
    ) -> None:
        nonlocal failure
        _set_check(name, "failed", message)
        if failure is not None:
            return
        if isinstance(exc, AuthenticationError):
            code, exit_code = "auth_failed", EXIT_AUTH_ERROR
        elif isinstance(
            exc,
            (PermissionDeniedError, ValidationError, ConflictError, CurationVetoError,
             NotFoundError),
        ):
            code, exit_code = "permission_or_request_failed", EXIT_CLIENT_ERROR
        failure = {
            "code": code,
            "message": message,
            "next_action": next_action,
            "exit_code": exit_code,
        }

    def _record_cleanup_failure(message: str, next_action: str) -> None:
        nonlocal failure
        _set_check("delete", "failed", message)
        if failure is None:
            _record_failure(
                "delete", message, next_action, code="cleanup_failed",
                exit_code=EXIT_SERVER_ERROR,
            )
            return
        failure["message"] = f"{failure['message']} Cleanup also failed."
        failure["next_action"] = f"{failure['next_action']} {next_action}"

    def _report() -> dict[str, object]:
        healthy = all(checks[name]["status"] == "passed" for name in check_names)
        report: dict[str, object] = {
            "edition": "cluster", "healthy": healthy, "checks": checks,
        }
        if context is not None:
            report["context"] = context
        if endpoint is not None:
            report["endpoint"] = endpoint
        if session_details is not None:
            report["session"] = session_details
        return report

    async def _do_checks() -> None:
        nonlocal memory_id, session_details
        try:
            try:
                await client.__aenter__()
                _set_check(
                    "endpoint_reachable", "passed", "MCP client connection established."
                )
            except AuthenticationError as exc:
                # API-key registration happens in __aenter__, after the endpoint responds.
                _set_check(
                    "endpoint_reachable", "passed", "MCP endpoint responded."
                )
                _record_failure(
                    "authenticated",
                    "The server rejected the configured credentials.",
                    "Run 'memoryhub login' or check the API key and OAuth configuration.",
                    exc=exc,
                )
                _skip_after("authenticated", "Authentication failed.")
            except Exception as exc:
                _record_failure(
                    "endpoint_reachable",
                    "Could not establish an MCP connection.",
                    "Check MEMORYHUB_URL and confirm the MCP endpoint is reachable.",
                    exc=exc,
                )
                _skip_after("endpoint_reachable", "The endpoint could not be reached.")

            if failure is None:
                try:
                    session, missing_permissions = _doctor_session_details(
                        await client.get_session()
                    )
                    session_details = session
                    remaining = session.get("remaining_seconds")
                    if isinstance(remaining, int) and remaining <= 0:
                        _record_failure(
                            "authenticated",
                            "The authenticated session has expired.",
                            "Run 'memoryhub login' to refresh the session, then retry.",
                            code="session_expired",
                            exit_code=EXIT_AUTH_ERROR,
                        )
                        _skip_after("authenticated", "The session has expired.")
                    elif missing_permissions:
                        missing = " and ".join(missing_permissions)
                        _record_failure(
                            "authenticated",
                            f"The session is missing {missing} permission.",
                            "Ask an administrator to grant memory:read:user and "
                            "memory:write:user (or equivalent broader scopes), then retry.",
                            code="insufficient_session_scopes",
                            exit_code=EXIT_CLIENT_ERROR,
                        )
                        _skip_after("authenticated", "Required session permissions are missing.")
                    else:
                        _set_check(
                            "authenticated", "passed", "Authenticated session verified."
                        )
                except Exception as exc:
                    _record_failure(
                        "authenticated",
                        "Could not verify an authenticated session.",
                        "Check the API key or OAuth credentials with 'memoryhub login', "
                        "and confirm the account is enabled.",
                        exc=exc,
                    )
                    _skip_after("authenticated", "Authentication could not be verified.")

            if failure is None:
                try:
                    write_result = await client.write(content, scope="user")
                    if write_result.memory is None:
                        _record_failure(
                            "write",
                            "The smoke-test write was gated and created no memory.",
                            "Check the account's write permission and review applicable "
                            "curation rules.",
                            code="write_rejected",
                            exit_code=EXIT_CLIENT_ERROR,
                        )
                        _skip_after("write", "No smoke-test memory was created.")
                    else:
                        memory_id = str(write_result.memory.id)
                        _set_check("write", "passed", "Smoke-test memory created.")
                except Exception as exc:
                    _record_failure(
                        "write",
                        "The smoke-test write failed.",
                        "Check the account's user-scope write permission and the server's "
                        "write path.",
                        exc=exc,
                    )
                    _skip_after("write", "The smoke-test write failed.")

            if failure is None:
                try:
                    search_result = await client.search(
                        content,
                        scope="user",
                        max_results=10,
                        mode="full_only",
                        raw_results=True,
                    )
                    if not any(
                        str(memory.id) == memory_id for memory in search_result.results
                    ):
                        _record_failure(
                            "search",
                            "Search did not return the smoke-test memory.",
                            "Check search availability, embedding services, and access to "
                            "user-scope memories.",
                        )
                        _skip_after("search", "Search did not find the smoke-test memory.")
                    else:
                        _set_check("search", "passed", "Smoke-test memory found by ID.")
                except Exception as exc:
                    _record_failure(
                        "search",
                        "The smoke-test search failed.",
                        "Check search availability, embedding services, and access to "
                        "user-scope memories.",
                        exc=exc,
                    )
                    _skip_after("search", "The smoke-test search failed.")

            if failure is None:
                try:
                    read_result = await client.read(memory_id)
                    if str(read_result.id) != memory_id or read_result.content != content:
                        _record_failure(
                            "read",
                            "Read returned unexpected smoke-test memory data.",
                            "Check user-scope read permission and the server's read path.",
                        )
                        _skip_after("read", "The smoke-test read did not match the write.")
                    else:
                        _set_check("read", "passed", "Smoke-test content verified.")
                except Exception as exc:
                    _record_failure(
                        "read",
                        "The smoke-test read failed.",
                        "Check user-scope read permission and the server's read path.",
                        exc=exc,
                    )
                    _skip_after("read", "The smoke-test read failed.")
        finally:
            if memory_id is not None:
                try:
                    delete_result = await client.delete(memory_id)
                    if delete_result.deleted_id == memory_id:
                        _set_check("delete", "passed", "Smoke-test memory deleted.")
                    else:
                        _record_cleanup_failure(
                            "Delete did not confirm the smoke-test memory ID.",
                            f"The test memory {memory_id} may remain; delete it manually.",
                        )
                except Exception:
                    _log.debug("doctor: smoke-test delete raised an exception", exc_info=True)
                    _record_cleanup_failure(
                        "Could not delete the smoke-test memory.",
                        f"The test memory {memory_id} may remain; delete it manually.",
                    )
            elif checks["delete"]["status"] == "pending":
                _set_check("delete", "skipped", "No smoke-test memory was created.")

            try:
                await client.__aexit__(None, None, None)
            except Exception:
                # Must not replace an already-recorded check or cleanup result.
                _log.debug("doctor: client teardown raised an exception", exc_info=True)

    _run(_do_checks())
    report = _report()

    if failure is None:
        if output == OutputFormat.json:
            json_success(report)
        elif output != OutputFormat.quiet:
            _print_doctor_cluster_table(report, None)
        return

    error_payload = {
        key: value for key, value in failure.items() if key != "exit_code"
    }
    if output == OutputFormat.json:
        err_console.print_json(
            json.dumps(
                {"status": "error", "data": report, "error": error_payload},
                default=str,
            )
        )
    elif output != OutputFormat.quiet:
        _print_doctor_cluster_table(report, error_payload)
    raise typer.Exit(int(failure["exit_code"]))


def _print_doctor_cluster_table(
    report: dict[str, object], error: dict[str, str | int] | None,
) -> None:
    """Render cluster diagnostic results without exposing exception details."""
    console.print("[bold]MemoryHub Doctor[/bold]\n")  # noqa: T201
    console.print("  Edition:    [cyan]cluster[/cyan]")  # noqa: T201
    if report.get("context"):
        console.print(f"  Context:    {report['context']}", markup=False)  # noqa: T201
    if report.get("endpoint"):
        console.print(f"  Server URL: {report['endpoint']}", markup=False)  # noqa: T201
    checks = report["checks"]
    if not isinstance(checks, dict):
        raise TypeError(f"expected dict for checks, got {type(checks).__name__}")
    labels = {
        "endpoint_reachable": "Endpoint",
        "authenticated": "Authentication",
        "write": "Write",
        "search": "Search",
        "read": "Read",
        "delete": "Delete",
    }
    for name, label in labels.items():
        check = checks[name]
        status = check["status"]
        color = {"passed": "green", "failed": "red", "skipped": "yellow"}.get(status, "white")
        console.print(
            f"  {label + ':':<16} [{color}]{status}[/{color}]  {check['detail']}"
        )  # noqa: T201

    session = report.get("session")
    if isinstance(session, dict):
        identity = session.get("name") or session.get("user_id")
        if identity:
            user_id = session.get("user_id")
            identity_text = str(identity)
            if user_id and user_id != identity:
                identity_text += f" ({user_id})"
            console.print(f"  Identity:        {identity_text}", markup=False)  # noqa: T201

        permissions = session.get("user_scope_permissions")
        if isinstance(permissions, dict):
            permission_text = (
                f"read {permissions.get('read', 'unreported')}, "
                f"write {permissions.get('write', 'unreported')}"
            )
            console.print(f"  User permissions: {permission_text}", markup=False)  # noqa: T201

        scopes = session.get("scopes")
        if isinstance(scopes, list):
            scope_text = ", ".join(str(scope) for scope in scopes) or "none reported"
            console.print(f"  Scopes:           {scope_text}", markup=False)  # noqa: T201

        expiry = session.get("expires_at")
        remaining = session.get("remaining_seconds")
        if expiry or remaining is not None:
            if isinstance(remaining, int):
                if remaining <= 0:
                    expiry_text = "expired"
                elif remaining < 60:
                    expiry_text = f"in {remaining}s"
                elif remaining < 3600:
                    expiry_text = f"in {remaining // 60}m"
                elif remaining < 86400:
                    expiry_text = f"in {remaining // 3600}h"
                else:
                    expiry_text = f"in {remaining // 86400}d"
            else:
                expiry_text = "time remaining unavailable"
            if expiry:
                expiry_text = f"{expiry} ({expiry_text})"
            if session.get("near_expiry"):
                expiry_text += " (near expiry)"
            console.print(f"  Session expires: {expiry_text}", markup=False)  # noqa: T201

        projects = session.get("projects")
        if isinstance(projects, list):
            project_text = ", ".join(str(project) for project in projects) or "none"
            console.print(f"  Projects:         {project_text}", markup=False)  # noqa: T201

    if error is not None:
        console.print(f"\n  Error: {error['message']}")  # noqa: T201
        console.print(f"  Next action: {error['next_action']}")  # noqa: T201


@app.command()
def dream(
    model: str = typer.Option(
        ..., "--model", "-m",
        help="LLM model name (e.g., llama3.2, gemini-2.0-flash)",
    ),
    url: str = typer.Option(
        "http://localhost:11434/v1",
        "--url",
        help="OpenAI-compatible API base URL (default: Ollama)",
    ),
    api_key: str = typer.Option(
        None, "--api-key", "-k",
        help="API key for the LLM endpoint (optional for Ollama)",
    ),
    thread_id: str = typer.Option(
        None, "--thread", "-t",
        help="Extract a specific thread by UUID (default: all pending)",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run",
        help="Show pending threads without extracting",
    ),
    procedures: bool = typer.Option(
        False, "--procedures",
        help="Also learn procedural graphs from tool-call trajectories (off by default)",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.table, "--output", "-o",
        help="Output format: table, json, quiet",
    ),
):
    """Extract facts from conversation threads using a local LLM.

    Runs the extraction pipeline against threads with unprocessed
    messages, using an OpenAI-compatible LLM endpoint. Designed for
    use with Ollama but works with any compatible endpoint.

    Examples:

        memoryhub dream --model llama3.2

        memoryhub dream --model gemini-2.0-flash \\
            --url https://generativelanguage.googleapis.com/v1beta/openai \\
            --api-key $GEMINI_API_KEY

        memoryhub dream --model llama3.2 --thread <uuid>

        memoryhub dream --model llama3.2 --procedures

    With --procedures, a second pass looks for a multi-step procedure in
    each thread with new tool calls and stores it as a candidate procedural
    graph (or adds the session as evidence to a matching one). It keeps its
    own cursor, so turning it on later still sees earlier threads.
    """
    try:
        import memoryhub_local  # noqa: F401
    except ImportError:
        err_console.print(
            "[red]memoryhub-local is not installed.[/red]\n"
            "Install with: pip install 'memoryhub[local]'"
        )
        raise typer.Exit(1)

    asyncio.run(_run_dream(model, url, api_key, thread_id, dry_run, output, procedures))


async def _run_dream(model, url, api_key, thread_id, dry_run, output, procedures=False):
    import logging

    logging.basicConfig(
        level=logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )

    from memoryhub_local.services.extraction import (
        extract_from_thread,
        get_pending_threads,
        make_http_llm_fn,
    )
    from memoryhub_local.startup import initialize_backend

    state = await initialize_backend(quiet=True)

    if dry_run:
        async with state.session_factory() as session:
            pending = await get_pending_threads(session)
            procedural_pending = (
                await _procedural_pending(session) if procedures else None
            )
        if output == OutputFormat.json:
            data: dict = {"pending": pending}
            if procedural_pending is not None:
                data["procedural_pending"] = procedural_pending
            json_success(data)
            return
        if procedural_pending:
            console.print(
                f"[dim]{len(procedural_pending)} thread(s) pending procedural extraction.[/dim]"
            )
        if not pending:
            console.print("[dim]No threads with pending extraction.[/dim]")
            return
        table = Table(title="Pending Threads")
        table.add_column("Thread ID", style="cyan")
        table.add_column("Title")
        table.add_column("Pending", justify="right")
        for t in pending:
            table.add_row(t["id"][:12] + "...", t.get("title") or "-", str(t["pending_count"]))
        console.print(table)
        return

    llm_fn = make_http_llm_fn(model, url, api_key)

    threads_to_process = []
    if thread_id:
        threads_to_process = [{"id": thread_id, "title": None}]
    else:
        async with state.session_factory() as session:
            threads_to_process = await get_pending_threads(session)

    if not threads_to_process and not procedures:
        if output == OutputFormat.json:
            json_success({"message": "no pending threads", "threads_processed": 0})
        else:
            console.print("[dim]No threads with pending extraction.[/dim]")
        return

    if output != OutputFormat.json:
        console.print(
            f"Extracting from {len(threads_to_process)} thread(s) "
            f"using [cyan]{model}[/cyan] at {url}"
        )

    results = []
    total_extracted = 0
    total_failures = 0

    for t_info in threads_to_process:
        tid = t_info["id"]
        title = t_info.get("title") or "untitled"
        try:
            async with state.session_factory() as session:
                r = await extract_from_thread(
                    session,
                    tid,
                    llm_fn=llm_fn,
                    embedding_service=state.embedding_service,
                    recall_backend=state.recall_backend,
                    extraction_model=model,
                )
                total_extracted += r.get("extracted_count", 0)
                total_failures += r.get("failures", 0)
                results.append({"thread_id": tid, "title": title, **r})
                if output != OutputFormat.json:
                    count = r.get("extracted_count", 0)
                    console.print(f"  {tid[:12]}... ({title}): {count} memories extracted")
        except Exception as exc:
            total_failures += 1
            results.append({"thread_id": tid, "title": title, "error": str(exc)})
            if output != OutputFormat.json:
                err_console.print(f"  [red]{tid[:12]}... ({title}): {exc}[/red]")

    procedural = (
        await _run_procedural_pass(state, model, url, api_key, thread_id, output)
        if procedures else None
    )

    if output == OutputFormat.json:
        data = {
            "threads_processed": len(results),
            "total_extracted": total_extracted,
            "total_failures": total_failures,
            "results": results,
        }
        if procedural is not None:
            data["procedures"] = procedural
        json_success(data)
    elif output != OutputFormat.quiet:
        console.print(
            f"\n[bold]Done.[/bold] {total_extracted} memories extracted, "
            f"{total_failures} failures across {len(results)} thread(s)."
        )
        if procedural is not None:
            console.print(
                f"Procedures: {procedural['created']} created, "
                f"{procedural['matched']} matched, {procedural['rejected']} rejected, "
                f"{procedural['errors']} errors across {len(procedural['results'])} thread(s)."
            )


async def _procedural_pending(session) -> list[dict]:
    from memoryhub_local.services.procedure_extraction import get_procedural_pending_threads

    return await get_procedural_pending_threads(session)


async def _run_procedural_pass(state, model, url, api_key, thread_id, output) -> dict:
    """Second dreaming pass: procedural graphs from tool-call trajectories (#554)."""
    from memoryhub_local.services.procedure_extraction import (
        extract_procedures_from_thread,
        get_procedural_pending_threads,
        make_http_complete_fn,
    )

    complete_fn = make_http_complete_fn(model, url, api_key)
    if thread_id:
        threads = [{"id": thread_id, "title": None}]
    else:
        async with state.session_factory() as session:
            threads = await get_procedural_pending_threads(session)

    summary = {"created": 0, "matched": 0, "rejected": 0, "errors": 0, "results": []}
    for t_info in threads:
        tid = t_info["id"]
        try:
            async with state.session_factory() as session:
                r = await extract_procedures_from_thread(
                    session, tid,
                    complete_fn=complete_fn,
                    embedding_service=state.embedding_service,
                    recall_backend=state.recall_backend,
                    extraction_model=model,
                )
        except Exception as exc:
            r = {"error": str(exc)}
        summary["created"] += r.get("created", 0)
        summary["matched"] += r.get("matched", 0)
        summary["rejected"] += len(r.get("rejections", []))
        summary["errors"] += 1 if r.get("error") else 0
        summary["results"].append({"thread_id": tid, **r})
        if output == OutputFormat.table:
            note = r.get("error") or r.get("skipped") or (
                f"{r.get('created', 0)} created, {r.get('matched', 0)} matched"
            )
            console.print(f"  {tid[:12]}... procedures: {note}")
    return summary


# ── Turn-level hooks (#313) ──────────────────────────────────────────────────


@app.command()
def rebias(
    message: str = typer.Argument(
        None, help="User message text (reads from stdin if omitted)",
    ),
    max_results: int = typer.Option(10, "--max", "-n", help="Maximum memories to return"),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.compact, "--output", "-o",
        help="Output format: compact (default), json, quiet",
    ),
):
    """Search for memories relevant to a user message and print for context injection.

    Designed for pre-turn hooks (e.g., Claude Code UserPromptSubmit).
    Reads the user's message, runs a relevance search, and outputs
    results in compact format suitable for additionalContext injection.

    Accepts input as:
      - A positional argument: memoryhub rebias "the user message"
      - Piped stdin (plain text): echo "message" | memoryhub rebias
      - Piped stdin (JSON with 'prompt' field): Claude Code hook payload

    Exits 0 on all failures for graceful degradation.
    """
    if message is None:
        if sys.stdin.isatty():
            raise typer.Exit(0)
        raw = sys.stdin.read().strip()
        if not raw:
            raise typer.Exit(0)
        # Try parsing as JSON (Claude Code hook payload has a 'prompt' field)
        try:
            payload = json.loads(raw)
            message = payload.get("prompt", "") if isinstance(payload, dict) else raw
        except (json.JSONDecodeError, ValueError):
            message = raw

    if not message:
        raise typer.Exit(0)

    _project_id = project_id or _get_project_id_default()

    try:
        client = _get_client(OutputFormat.quiet)

        async def _do():
            async with client:
                return await client.search(
                    message, max_results=max_results,
                    project_id=_project_id,
                )

        result = asyncio.run(_do())
    except (SystemExit, Exception) as exc:
        print(f"memoryhub rebias: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise typer.Exit(0)

    if not result or not result.results:
        raise typer.Exit(0)

    if output == OutputFormat.json:
        json_success(result.model_dump())
        return
    if output == OutputFormat.quiet:
        return

    _print_compact(result.results, _project_id)


@app.command()
def extract(
    response: str = typer.Argument(
        None, help="Assistant response text (reads from stdin if omitted)",
    ),
    project_id: str | None = typer.Option(
        None, "--project-id", "-p", help="Project ID",
    ),
    session_id: str | None = typer.Option(
        None, "--session-id", help="Session ID for provenance tracking",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.quiet, "--output", "-o",
        help="Output format: quiet (default), json, table",
    ),
):
    """Extract facts, decisions, and preferences from a model response.

    Designed for post-turn hooks (e.g., Claude Code Stop).
    Reads the model's response, extracts candidate memories via the
    SDK extraction pipeline, and writes high-confidence candidates
    automatically. Deduplicates against existing memories.

    Accepts input as:
      - A positional argument: memoryhub extract "the response text"
      - Piped stdin (plain text): echo "response" | memoryhub extract
      - Piped stdin (JSON with 'last_assistant_message' field): Claude Code Stop payload

    Exits 0 on all failures for graceful degradation.
    """
    if response is None:
        if sys.stdin.isatty():
            raise typer.Exit(0)
        raw = sys.stdin.read().strip()
        if not raw:
            raise typer.Exit(0)
        try:
            payload = json.loads(raw)
            if isinstance(payload, dict):
                response = payload.get("last_assistant_message", "") or payload.get("content", "")
                if session_id is None:
                    session_id = payload.get("session_id")
            else:
                response = raw
        except (json.JSONDecodeError, ValueError):
            response = raw

    if not response or len(response) < 20:
        raise typer.Exit(0)

    _project_id = project_id or _get_project_id_default()

    try:
        client = _get_client(OutputFormat.quiet)

        async def _do():
            from memoryhub.extraction.extractors import (
                DecisionTraceExtractor,
                PreferenceExtractor,
                RelationshipExtractor,
            )
            from memoryhub.extraction.models import TraceEvent
            from memoryhub.extraction.pipeline import ExtractionPipeline

            async with client:
                pipeline = ExtractionPipeline(
                    client=client,
                    extractors=[
                        DecisionTraceExtractor(),
                        PreferenceExtractor(),
                        RelationshipExtractor(),
                    ],
                    project_id=_project_id,
                    auto_write=True,
                    scope="user",
                )

                event = TraceEvent.assistant_message(
                    content=response,
                    metadata={"session_id": session_id} if session_id else None,
                )
                return await pipeline.observe(event)

        result = asyncio.run(_do())
    except (SystemExit, Exception) as exc:
        print(f"memoryhub extract: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise typer.Exit(0)

    if output == OutputFormat.json:
        json_success({
            "candidates": len(result.candidates),
            "written": result.written,
            "filtered": len(result.filtered),
            "reviewed": len(result.reviewed),
        })
        return
    if output == OutputFormat.quiet:
        return

    written = len(result.written)
    filtered = len(result.filtered)
    if written or filtered:
        console.print(  # noqa: T201
            f"[green]Extracted:[/green] {written} written, "
            f"{filtered} duplicates filtered"
        )


@app.command()
def mcp():
    """Start a local MCP server (personal edition).

    Launches a stdio MCP server backed by SQLite at
    ~/.local/share/memoryhub/memoryhub.db. No API key or cluster
    connection required.

    Install with: pip install "memoryhub[local]"
    Register with Claude Code: claude mcp add memoryhub -- memoryhub mcp
    """
    try:
        from memoryhub_local.server import run_server
    except ImportError:
        err_console.print(
            "[red]memoryhub-local is not installed.[/red]\n"
            "Install with: pip install 'memoryhub[local]'"
        )
        raise typer.Exit(1)

    asyncio.run(run_server())


if __name__ == "__main__":
    app()
