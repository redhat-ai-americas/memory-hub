"""Dashboard role changes with durable intent before external RBAC mutation."""

from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.services.audit import stage_event


class RoleGrantGateway(Protocol):
    async def set_direct_role(self, username: str, role: str | None, actor: str) -> str | None: ...


class SelfRoleChangeError(ValueError):
    """The current administrator cannot demote or revoke their own grant."""


async def set_dashboard_role(
    db: AsyncSession, gateway: RoleGrantGateway, *, tenant_id: str,
    actor: str, username: str, role: str | None,
) -> str | None:
    if actor == username and role != "admin":
        raise SelfRoleChangeError("An administrator cannot remove their own admin role")
    # Kubernetes and PostgreSQL do not share a transaction. Commit the intent
    # before changing RBAC, so a crash cannot leave an unrecorded action.
    stage_event(
        db, actor_id=actor, tenant_id=tenant_id, event_type="access.role_requested",
        scope="session", owner_id=username, metadata={"requested_role": role},
    )
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    try:
        previous = await gateway.set_direct_role(username, role, actor)
    except Exception:
        stage_event(
            db, actor_id=actor, tenant_id=tenant_id, event_type="access.role_failed",
            scope="session", owner_id=username, metadata={"requested_role": role},
        )
        await db.commit()
        raise
    stage_event(
        db, actor_id=actor, tenant_id=tenant_id, event_type="access.role_applied",
        scope="session", owner_id=username,
        metadata={"previous_role": previous, "role": role},
    )
    await db.commit()
    return previous
