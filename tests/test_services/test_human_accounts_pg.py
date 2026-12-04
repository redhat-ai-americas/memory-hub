"""Account suspension and required audit share a PostgreSQL transaction."""

import os
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from memoryhub_core.models.audit import AuditLog
from memoryhub_core.models.human_identity import HumanIdentity
from memoryhub_core.services.human_accounts import AccountSelfChangeError, set_account_disabled


def database_url() -> str:
    return (
        f"postgresql+asyncpg://{os.getenv('MEMORYHUB_DB_USER', 'memoryhub')}:"
        f"{os.getenv('MEMORYHUB_DB_PASSWORD', 'memoryhub-test')}@"
        f"{os.getenv('MEMORYHUB_DB_HOST', 'localhost')}:"
        f"{os.getenv('MEMORYHUB_DB_PORT', '15433')}/"
        f"{os.getenv('MEMORYHUB_DB_NAME', 'memoryhub')}"
    )


@pytest.mark.asyncio
async def test_suspend_and_audit_commit_together_then_audit_failure_rolls_back(monkeypatch):
    engine = create_async_engine(database_url())
    try:
        try:
            async with engine.connect() as conn:
                await conn.exec_driver_sql("select 1")
        except Exception:
            if os.getenv("MEMORYHUB_REQUIRE_PG") == "1":
                pytest.fail("PostgreSQL is required")
            pytest.skip("PostgreSQL is not available")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        tenant = f"account-test-{uuid.uuid4()}"
        profile_id = str(uuid.uuid4())
        async with sessions() as db:
            db.add(HumanIdentity(
                id=profile_id, tenant_id=tenant, issuer="test", subject=profile_id,
                username="alice", display_name="Alice",
            ))
            await db.commit()
            await set_account_disabled(
                db, tenant_id=tenant, profile_id=profile_id, actor="admin", disabled=True,
            )
        async with sessions() as db:
            profile = (await db.execute(select(HumanIdentity).where(HumanIdentity.id == profile_id))).scalar_one()
            events = (await db.execute(select(AuditLog).where(AuditLog.tenant_id == tenant))).scalars().all()
            assert profile.disabled_at is not None
            assert [event.event_type for event in events] == ["account.suspended"]

        def fail_audit(*_args, **_kwargs):
            raise RuntimeError("audit unavailable")

        monkeypatch.setattr("memoryhub_core.services.human_accounts.stage_event", fail_audit)
        async with sessions() as db:
            with pytest.raises(RuntimeError):
                await set_account_disabled(
                    db, tenant_id=tenant, profile_id=profile_id, actor="admin", disabled=False,
                )
            with pytest.raises(AccountSelfChangeError):
                await set_account_disabled(
                    db, tenant_id=tenant, profile_id=profile_id, actor="alice", disabled=False,
                )
        async with sessions() as db:
            profile = (await db.execute(select(HumanIdentity).where(HumanIdentity.id == profile_id))).scalar_one()
            assert profile.disabled_at is not None
            events = (await db.execute(select(AuditLog).where(AuditLog.tenant_id == tenant))).scalars().all()
            assert len(events) == 1
    finally:
        await engine.dispose()
