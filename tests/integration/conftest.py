"""Integration test fixtures connecting to PostgreSQL + pgvector, Valkey, and MinIO.

Use the helper script, which generates ephemeral service credentials and starts
and stops the local stack:

    ./scripts/run-integration-tests.sh

The helper also applies the auth schema and starts the auth and MCP HTTP
services locally for cross-service coverage. It can use externally managed
PostgreSQL, Valkey, and S3 services when configured. The fixture truncates
application tables and flushes the selected Valkey database.
The S3 fixture creates and removes a dedicated bucket. External DB and Valkey
endpoints must be isolated for integration tests. Migration round-trip coverage
also needs MEMORYHUB_MIGRATION_DB_ADMIN_URL using a PostgreSQL superuser; it
creates a uniquely named database and installs pgvector there before dropping it.

Connection defaults match the compose file; override with env vars:
    MEMORYHUB_DB_HOST, MEMORYHUB_DB_PORT, MEMORYHUB_DB_USER,
    MEMORYHUB_DB_PASSWORD, MEMORYHUB_DB_NAME,
    MEMORYHUB_MIGRATION_DB_ADMIN_URL, MEMORYHUB_VALKEY_URL
    MEMORYHUB_S3_ENDPOINT, MEMORYHUB_S3_ACCESS_KEY, MEMORYHUB_S3_SECRET_KEY,
    MEMORYHUB_S3_SECURE
"""

import asyncio
import os
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from memoryhub_core.config import DatabaseSettings, MinIOSettings
from memoryhub_core.services.embeddings import MockEmbeddingService
from memoryhub_core.services.valkey_client import ValkeyClient, ValkeySettings, set_valkey_client
from memoryhub_core.storage.s3 import S3StorageAdapter


def pytest_collection_modifyitems(config, items):
    """Auto-mark every test collected under tests/integration/ as 'integration'."""
    from pathlib import Path

    integration_dir = Path(__file__).parent
    for item in items:
        item_path = Path(item.fspath)
        try:
            item_path.relative_to(integration_dir)
            item.add_marker(pytest.mark.integration)
        except ValueError:
            pass


def _build_db_url() -> str:
    """Build the asyncpg URL from env vars (with compose-file defaults)."""
    settings = DatabaseSettings()
    # Port default is 5432 in DatabaseSettings; use 15433 for integration tests
    # unless MEMORYHUB_DB_PORT is explicitly set.
    port = int(os.environ.get("MEMORYHUB_DB_PORT", 15433))
    return (
        f"postgresql+asyncpg://{settings.user}:{settings.password}"
        f"@{settings.host}:{port}/{settings.name}"
    )


def _run_alembic_upgrade() -> None:
    """Run 'alembic upgrade head' using the test database connection settings.

    Passes MEMORYHUB_DB_* env vars so alembic/env.py picks up the right URL.
    Sets MEMORYHUB_DB_PORT to 15433 if not already set.
    """
    env = os.environ.copy()
    env.setdefault("MEMORYHUB_DB_HOST", "localhost")
    env.setdefault("MEMORYHUB_DB_PORT", "15433")
    env.setdefault("MEMORYHUB_DB_USER", "memoryhub")
    env.setdefault("MEMORYHUB_DB_PASSWORD", "")
    env.setdefault("MEMORYHUB_DB_NAME", "memoryhub")

    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"alembic upgrade head failed (exit {result.returncode}):\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )


# Application tables to clear between tests. CASCADE handles foreign-key
# dependencies; alembic_version is intentionally retained between tests.
_TRUNCATE_TABLES = [
    "audit_log",
    "campaign_memberships",
    "campaigns",
    "contradiction_reports",
    "conversation_extraction_failures",
    "conversation_extractions",
    "conversation_messages",
    "conversation_threads",
    "curator_rules",
    "memory_relationships",
    "memory_nodes",
    "memoryhub_ui_agent_owners",
    "project_memberships",
    "projects",
    "purge_log",
    "reconciliation_decisions",
    "role_assignments",
]


@pytest.fixture(scope="session")
def _db_schema():
    """Session-scoped: run migrations once before any integration test."""
    _run_alembic_upgrade()


@pytest.fixture
async def async_session(_db_schema) -> AsyncSession:
    """Async SQLAlchemy session connected to the real PostgreSQL instance.

    Creates a fresh session per test and truncates all tables after each
    test so the next test starts from a clean slate.
    """
    db_url = _build_db_url()
    engine = create_async_engine(db_url, echo=False)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with session_factory() as session:
            try:
                yield session
            finally:
                # Truncate all tables in a single statement to keep tests
                # isolated, even when the test raises or leaves a failed
                # transaction behind.
                await session.rollback()
                table_list = ", ".join(_TRUNCATE_TABLES)
                await session.execute(text(f"TRUNCATE TABLE {table_list} RESTART IDENTITY CASCADE"))
                await session.commit()
    finally:
        await engine.dispose()


@pytest.fixture
def embedding_service():
    """Deterministic MockEmbeddingService — tests pgvector storage, not the model."""
    return MockEmbeddingService()


def _build_valkey_url() -> str:
    """Build the Valkey URL from env vars (with compose-file defaults)."""
    return os.environ.get("MEMORYHUB_VALKEY_URL", "redis://localhost:16379/0")


@pytest.fixture
async def valkey_client():
    """Real Valkey client connected to the configured Valkey service.

    Flushes the database after each test so the next test starts clean.
    Registers itself as the module-level default so service code that
    calls ``get_valkey_client()`` picks it up automatically.
    """
    settings = ValkeySettings(
        url=_build_valkey_url(),
        broadcast_pop_timeout_seconds=2,  # fast tests
    )
    client = ValkeyClient(settings=settings)
    set_valkey_client(client)
    try:
        yield client
    finally:
        # Flush all keys so the next test starts clean.
        raw = await client._get_client()
        await raw.flushdb()
        await client.close()
        set_valkey_client(None)


@pytest.fixture
async def minio_adapter():
    """S3 adapter using a fresh bucket that is removed after the test."""
    base_settings = MinIOSettings()
    bucket = f"memoryhub-it-{uuid.uuid4().hex}"
    settings = MinIOSettings(
        endpoint=base_settings.endpoint,
        access_key=base_settings.access_key,
        secret_key=base_settings.secret_key,
        secure=base_settings.secure,
        bucket=bucket,
    )
    adapter = S3StorageAdapter(settings)
    try:
        yield adapter
    finally:
        # The bucket name is unique to this fixture. If the first signed S3
        # request failed, ensure_bucket never marked it verified and no test
        # object could have been written; avoid repeating that failing request
        # during teardown and obscuring the original error.
        if adapter._bucket_verified:
            exists = await asyncio.to_thread(adapter._client.bucket_exists, bucket)
        else:
            exists = False
        if exists:
            deletion_error: Exception | None = None
            try:
                objects = await asyncio.to_thread(
                    lambda: list(adapter._client.list_objects(bucket, recursive=True))
                )
                await adapter.delete_contents([obj.object_name for obj in objects])
            except Exception as exc:
                deletion_error = exc

            try:
                await asyncio.to_thread(adapter._client.remove_bucket, bucket)
            except Exception as exc:
                if deletion_error is None:
                    raise
                deletion_error.add_note(
                    f"Also failed to remove MinIO bucket {bucket!r}: {exc}"
                )

            if deletion_error is not None:
                raise deletion_error
