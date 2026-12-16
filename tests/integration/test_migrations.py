"""Guards on the Alembic revision graph itself.

These tests read the migration scripts off disk and need no database. They
live under tests/integration/ because that is the only job whose path filter
watches `alembic/**`, so a bad revision graph is caught in CI rather than at
deploy time.

Motivating incident: #533 and #592 were both branched from 027 and merged in
the same batch, producing two revisions numbered 028 with no shared ancestor.
`alembic upgrade head` then failed with "Multiple head revisions are present",
which broke conftest's upgrade step and blocked every later schema PR.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import uuid
from contextlib import closing
from pathlib import Path

import psycopg2
import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from psycopg2 import sql
from sqlalchemy.engine import URL, make_url

REPO_ROOT = Path(__file__).resolve().parents[2]
VERSIONS_DIR = REPO_ROOT / "alembic" / "versions"


def _migration_admin_url() -> URL:
    """Get an admin connection used only to create/drop the disposable DB."""
    configured_url = os.environ.get("MEMORYHUB_MIGRATION_DB_ADMIN_URL")
    if configured_url:
        return make_url(configured_url).set(drivername="postgresql", database="postgres")

    # Keep the documented local Compose workflow convenient, while refusing
    # to guess admin credentials for a remote database. The integration runner
    # requires the explicit URL in external mode.
    host = os.environ.get("MEMORYHUB_DB_HOST", "localhost")
    if host not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail(
            "Set MEMORYHUB_MIGRATION_DB_ADMIN_URL to a PostgreSQL admin URL "
            "for the isolated integration database host."
        )
    return URL.create(
        "postgresql",
        username=os.environ.get("MEMORYHUB_DB_USER", "memoryhub"),
        password=os.environ.get("MEMORYHUB_DB_PASSWORD", ""),
        host=host,
        port=int(os.environ.get("MEMORYHUB_DB_PORT", "15433")),
        database="postgres",
    )


@pytest.fixture
def disposable_migration_database():
    """Create a unique DB and guarantee it is removed after the round-trip."""
    database_name = f"memoryhub_migration_it_{uuid.uuid4().hex}"
    admin_url = _migration_admin_url()
    admin_dsn = admin_url.render_as_string(hide_password=False)

    try:
        with closing(psycopg2.connect(admin_dsn)) as connection:
            connection.autocommit = True
            with connection.cursor() as cursor:
                cursor.execute(
                    sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
                )
    except psycopg2.Error as exc:
        pytest.fail(
            "Could not create the disposable Alembic database "
            f"({type(exc).__name__}); check MEMORYHUB_MIGRATION_DB_ADMIN_URL "
            "and its CREATEDB permission."
        )

    try:
        yield database_name
    finally:
        try:
            with closing(psycopg2.connect(admin_dsn)) as connection:
                connection.autocommit = True
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE datname = %s AND pid <> pg_backend_pid()",
                        (database_name,),
                    )
                    cursor.execute(
                        sql.SQL("DROP DATABASE IF EXISTS {}").format(
                            sql.Identifier(database_name)
                        )
                    )
        except psycopg2.Error as exc:
            pytest.fail(
                "Could not clean up the disposable Alembic database "
                f"({type(exc).__name__}); remove database {database_name!r} manually."
            )


def _run_alembic(database_name: str, *arguments: str) -> None:
    """Run one Alembic command against the disposable database only."""
    admin_url = _migration_admin_url()
    env = os.environ.copy()
    env.update(
        {
            "MEMORYHUB_DB_HOST": admin_url.host or "localhost",
            "MEMORYHUB_DB_PORT": str(admin_url.port or 5432),
            "MEMORYHUB_DB_USER": admin_url.username or "",
            "MEMORYHUB_DB_PASSWORD": admin_url.password or "",
            "MEMORYHUB_DB_NAME": database_name,
        }
    )
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        safe_output = f"{result.stdout}\n{result.stderr}"
        for secret in {admin_url.password, env["MEMORYHUB_DB_PASSWORD"]}:
            if secret:
                safe_output = safe_output.replace(secret, "[REDACTED]")
        pytest.fail(
            f"alembic {' '.join(arguments)} failed for disposable database "
            f"{database_name!r} (exit {result.returncode}). Check that "
            "MEMORYHUB_MIGRATION_DB_ADMIN_URL uses a PostgreSQL superuser "
            "with permission to create the pgvector extension:\n"
            f"{safe_output}"
        )


def _literal(node: ast.AST) -> object:
    """Best-effort literal eval; returns None for anything non-constant."""
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError):
        return None


def _parse_revision(path: Path) -> tuple[str | None, tuple[str, ...]]:
    """Read ``revision`` and ``down_revision`` out of one migration script.

    Parsed with ``ast`` rather than through alembic's own loader on purpose.
    When a ``down_revision`` names a revision that is not on disk, that loader
    raises a bare ``KeyError`` from inside ``alembic/script/revision.py`` and
    takes down every test that touches the graph, which is the opposite of a
    readable failure.
    """
    tree = ast.parse(path.read_text(), filename=str(path))
    revision: str | None = None
    down: tuple[str, ...] = ()

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not isinstance(target, ast.Name):
                continue
            if target.id == "revision":
                value = _literal(node.value)
                revision = value if isinstance(value, str) else None
            elif target.id == "down_revision":
                value = _literal(node.value)
                if isinstance(value, str):
                    down = (value,)
                elif isinstance(value, (tuple, list)):
                    down = tuple(v for v in value if isinstance(v, str))
                else:  # None, for the base revision
                    down = ()

    return revision, down


@pytest.fixture(scope="module")
def on_disk() -> dict[str, tuple[str, ...]]:
    """Map revision id -> its down_revision ids, parsed straight off disk."""
    parsed: dict[str, tuple[str, ...]] = {}
    for path in sorted(VERSIONS_DIR.glob("*.py")):
        revision, down = _parse_revision(path)
        if revision is not None:
            parsed[revision] = down
    return parsed


@pytest.fixture(scope="module")
def script_directory() -> ScriptDirectory:
    """The server's Alembic revision graph, loaded from alembic.ini."""
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    return ScriptDirectory.from_config(config)


def test_every_down_revision_resolves(on_disk: dict[str, tuple[str, ...]]) -> None:
    """Every ``down_revision`` must name a revision that exists on disk.

    Catches a rebase or rename that rewrote a parent reference, which alembic
    itself only reports as ``KeyError: '<name>'`` with no indication of which
    file is at fault.
    """
    assert on_disk, f"No migrations parsed out of {VERSIONS_DIR}"

    dangling = {
        revision: [parent for parent in parents if parent not in on_disk] for revision, parents in on_disk.items()
    }
    dangling = {rev: missing for rev, missing in dangling.items() if missing}

    assert not dangling, "These revisions name a down_revision that does not exist on disk: " + "; ".join(
        f"{rev} -> {sorted(missing)}" for rev, missing in sorted(dangling.items())
    )


def test_single_head(on_disk: dict[str, tuple[str, ...]], script_directory: ScriptDirectory) -> None:
    """`alembic upgrade head` is only unambiguous when there is exactly one head.

    If this fails, two migrations were branched from the same parent and merged
    without a merge revision. Fix with:

        alembic merge --rev-id NNN_merge_<what> -m "<why>" heads
    """
    _skip_if_dangling(on_disk)

    heads = script_directory.get_heads()
    assert len(heads) == 1, (
        f"Expected exactly 1 Alembic head, found {len(heads)}: {sorted(heads)}. "
        "Two migrations share a parent and need a merge revision."
    )


def test_every_revision_is_reachable_from_head(
    on_disk: dict[str, tuple[str, ...]], script_directory: ScriptDirectory
) -> None:
    """Every revision on disk must be walkable from the single head to base.

    Catches a migration that was added to the directory but orphaned, for
    example by a merge revision that only rejoined some of the branches.
    """
    _skip_if_dangling(on_disk)

    heads = script_directory.get_heads()
    if len(heads) != 1:
        pytest.skip(f"graph has {len(heads)} heads; see test_single_head")

    head = heads[0]
    reachable = {rev.revision for rev in script_directory.walk_revisions("base", head)}
    orphaned = set(on_disk) - reachable
    assert not orphaned, f"Revisions exist on disk but are not reachable from head {head!r}: {sorted(orphaned)}"


def test_alembic_upgrade_downgrade_upgrade_round_trip(
    disposable_migration_database: str,
    script_directory: ScriptDirectory,
) -> None:
    """Exercise real DDL on a throwaway DB without downgrading the suite DB."""
    _run_alembic(disposable_migration_database, "upgrade", "head")
    _run_alembic(disposable_migration_database, "downgrade", "-1")
    _run_alembic(disposable_migration_database, "upgrade", "head")

    admin_url = _migration_admin_url().set(database=disposable_migration_database)
    with (
        closing(psycopg2.connect(admin_url.render_as_string(hide_password=False))) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute("SELECT version_num FROM alembic_version")
        version = cursor.fetchone()

    assert version is not None
    assert version[0] == script_directory.get_current_head()


def _skip_if_dangling(on_disk: dict[str, tuple[str, ...]]) -> None:
    """Defer to test_every_down_revision_resolves for the readable message."""
    if any(parent not in on_disk for parents in on_disk.values() for parent in parents):
        pytest.skip("graph has a dangling down_revision; see test_every_down_revision_resolves")
