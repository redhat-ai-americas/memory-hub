"""Store one connection-check result atomically with its audit event."""

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.services.audit import stage_event


def stage_result(db: AsyncSession, access: Access, result: dict) -> None:
    actor = access.principal.username
    stage_event(db, actor_id=actor, tenant_id=access.principal.tenant_id,
                event_type="connection.checked", scope="session", owner_id=actor,
                metadata={"result": result})
