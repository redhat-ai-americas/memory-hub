"""Tenant memory-role grants; the caller owns the transaction."""

from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.models.role import RoleAssignment
from memoryhub_core.queries import identity_roles as queries
from memoryhub_core.services.audit import stage_event


class RoleGrantConflictError(Exception):
    """A concurrent grant changed the requested role."""


SubjectKind = Literal["person", "client"]


def _admin(access: Access) -> None:
    if access.principal.role != "admin":
        raise PermissionError("Only platform admins manage memory-role grants")


def _stage_role_event(db: AsyncSession, access: Access, *, event_type: str, subject_id: str,
                      subject_kind: SubjectKind, role: str, owner: str | None) -> None:
    metadata = {"subject_id": subject_id, "subject_kind": subject_kind, "role": role}
    metadata["client_id" if subject_kind == "client" else "username"] = subject_id
    stage_event(
        db,
        actor_id=access.principal.username,
        tenant_id=access.principal.tenant_id,
        event_type=event_type,
        scope="identity",
        owner_id=owner or (subject_id if subject_kind == "person" else access.principal.username),
        metadata=metadata,
    )


async def assign(
    db: AsyncSession,
    access: Access,
    *,
    subject_id: str,
    subject_kind: SubjectKind,
    role: str,
    owner: str | None = None,
) -> bool:
    """Grant a memory role directly to one person or OAuth client."""
    _admin(access)
    tenant = access.principal.tenant_id
    if await queries.grant_row(db, tenant, subject_id, role):
        return False
    try:
        async with db.begin_nested():
            db.add(RoleAssignment(user_id=subject_id, role_name=role, tenant_id=tenant,
                                  assigned_by=access.principal.username))
            await db.flush()
    except IntegrityError as exc:
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) != "uq_role_assignments_member":
            raise
        raise RoleGrantConflictError("This role was assigned concurrently; reload and try again") from None
    _stage_role_event(db, access, event_type="identity.role_assigned", subject_id=subject_id,
                      subject_kind=subject_kind, role=role, owner=owner)
    return True


async def revoke(
    db: AsyncSession,
    access: Access,
    *,
    subject_id: str,
    subject_kind: SubjectKind,
    role: str,
    owner: str | None = None,
) -> bool:
    """Remove a direct role grant from one person or OAuth client."""
    _admin(access)
    tenant = access.principal.tenant_id
    row = await queries.grant_row(db, tenant, subject_id, role, lock=True)
    if row is None:
        return False
    await db.delete(row)
    await db.flush()
    _stage_role_event(db, access, event_type="identity.role_revoked", subject_id=subject_id,
                      subject_kind=subject_kind, role=role, owner=owner)
    return True
