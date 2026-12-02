"""Role-scope grants for an OAuth client; the caller owns the transaction."""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.role import RoleAssignment
from memoryhub_core.queries import identity_roles as queries
from memoryhub_core.services.audit import stage_event


class RoleGrantConflictError(Exception):
    """A concurrent grant changed the requested role."""


def _admin(access: Access) -> None:
    if access.principal.role != "admin":
        raise PermissionError("Only platform admins manage agent role grants")


async def assign(db: AsyncSession, access: Access, *, client_id: str, role: str, owner: str | None) -> bool:
    """Grant a role scope to this client; return false when it already has it."""
    _admin(access)
    tenant = access.principal.tenant_id
    if await queries.grant_row(db, tenant, client_id, role):
        return False
    try:
        async with db.begin_nested():
            db.add(RoleAssignment(user_id=client_id, role_name=role, tenant_id=tenant,
                                  assigned_by=access.principal.username))
            await db.flush()
    except IntegrityError as exc:
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) != "uq_role_assignments_member":
            raise
        raise RoleGrantConflictError("This role was assigned concurrently; reload and try again") from None
    stage_event(db, actor_id=access.principal.username, tenant_id=tenant,
                event_type="identity.role_assigned", scope="identity",
                owner_id=owner or access.principal.username,
                metadata={"client_id": client_id, "role": role})
    return True


async def revoke(db: AsyncSession, access: Access, *, client_id: str, role: str, owner: str | None) -> bool:
    """Remove a role scope from this client; return false when absent."""
    _admin(access)
    tenant = access.principal.tenant_id
    row = await queries.grant_row(db, tenant, client_id, role, lock=True)
    if row is None:
        return False
    await db.delete(row)
    await db.flush()
    stage_event(db, actor_id=access.principal.username, tenant_id=tenant,
                event_type="identity.role_revoked", scope="identity",
                owner_id=owner or access.principal.username,
                metadata={"client_id": client_id, "role": role})
    return True
