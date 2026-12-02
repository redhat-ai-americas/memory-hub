"""Durable, content-free evidence that an inline curation rule fired."""

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.models.audit import AuditLog


def stage_rule_hits(
    session: AsyncSession, *, rules: list[str], actor_id: str | None,
    driver_id: str | None, owner_id: str, scope: str, tenant_id: str,
    decision: str = "allowed",
) -> None:
    """Stage one hit per effective rule in the caller's transaction."""
    # Direct Core callers may not have an authenticated principal. Attribute
    # those events to Core itself rather than impersonating the memory owner.
    event_actor = actor_id or driver_id or "core-service"
    event_driver = driver_id or event_actor
    for name in dict.fromkeys(rules):
        session.add(AuditLog(
            event_type="curation.rule_matched", actor_id=event_actor,
            driver_id=event_driver, scope=scope, owner_id=owner_id,
            tenant_id=tenant_id, decision=decision,
            event_metadata={"rule": name},
        ))


async def record_denied_rule_hits(
    session: AsyncSession, *, rules: list[str], actor_id: str | None,
    driver_id: str | None, owner_id: str, scope: str, tenant_id: str,
) -> None:
    """Commit denied hits independently so the refused write can roll back."""
    if not rules:
        return
    if session.bind is None:
        raise RuntimeError("A database engine is required to audit denied rule hits")
    async with AsyncSession(bind=session.bind) as audit_session:
        stage_rule_hits(
            audit_session, rules=rules, actor_id=actor_id,
            driver_id=driver_id, owner_id=owner_id, scope=scope,
            tenant_id=tenant_id, decision="denied",
        )
        await audit_session.commit()
