"""PostgreSQL regression for concurrent refresh-token rotation."""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from src.errors import OAuthError
from src.models import Base, OAuthClient, RefreshToken
from src.routes import token as token_routes
from src.tokens import create_refresh_token


@pytest.mark.asyncio
async def test_one_refresh_token_cannot_rotate_twice(monkeypatch):
    url = os.getenv("AUTH_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("AUTH_TEST_POSTGRES_URL is required for the PostgreSQL race test")

    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"'))
            await connection.run_sync(Base.metadata.create_all)

        client_id = f"refresh-race-{uuid.uuid4()}"
        raw, digest = create_refresh_token()
        now = datetime.now(UTC)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            session.add(OAuthClient(
                id=str(uuid.uuid4()), client_id=client_id, client_secret_hash="", client_name="Race test",
                identity_type="service", tenant_id="race-test", default_scopes=["memory:read"],
                active=True, public=True,
            ))
            await session.flush()
            session.add(RefreshToken(
                id=str(uuid.uuid4()), token_hash=digest, client_id=client_id, subject=client_id,
                scopes=["memory:read"], tenant_id="race-test", origin="client",
                family_id=str(uuid.uuid4()), family_started_at=now,
                expires_at=now + timedelta(hours=1),
            ))
            await session.commit()

        statements = []

        @event.listens_for(engine.sync_engine, "before_cursor_execute")
        def record_statement(_connection, _cursor, statement, _parameters, _context, _many):
            if "refresh_tokens" in statement.lower() and "select" in statement.lower():
                statements.append(statement.lower())

        monkeypatch.setattr(token_routes, "entitlements_enabled", lambda: False)

        async def rotate():
            async with factory() as session:
                try:
                    return await token_routes._handle_refresh_token(client_id, None, raw, session)
                except OAuthError as exc:
                    return exc

        results = await asyncio.gather(rotate(), rotate())
        assert sum(isinstance(result, dict) for result in results) == 1
        assert sum(isinstance(result, OAuthError) for result in results) == 1
        assert any("for update" in statement for statement in statements)

        async with factory() as session:
            tokens = (await session.execute(select(RefreshToken).where(RefreshToken.client_id == client_id)))\
                .scalars().all()
            assert len(tokens) == 2
            # Reuse is treated as compromise: the second attempt revokes the new token's family.
            assert all(row.revoked for row in tokens)
    finally:
        await engine.dispose()
