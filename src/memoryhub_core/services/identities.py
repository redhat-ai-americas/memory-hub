"""Who an agent belongs to: assign, change, clear and link the one owner binding.

There is one owner model, ``models.agent_owner.AgentOwner`` (the auth service
maps the same table). Every change here locks the binding row, validates the
new owner, and stages an audit event in the caller's transaction; the caller
commits. A binding takes effect on the person's next request, because the
dashboard loads grants from it on every request
(``queries.identities.load_human_grants``).

``people`` identifies names that must not be treated as OAuth agents. It is
also used when a person proves ownership of an unclaimed agent. An Admin may
assign an agent to an exact SSO username that has not signed in yet, as with
an OpenShift subject grant; the binding takes effect for that username when
they authenticate.
"""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from memoryhub_core.authorization.human import Access
from memoryhub_core.exceptions import IdentityConflictError, IdentityForbiddenError
from memoryhub_core.models.agent_owner import AgentOwner
from memoryhub_core.queries import identities as identity_queries
from memoryhub_core.services.audit import stage_event


async def assign_owner(
    session: AsyncSession, access: Access, *, client_id: str, owner: str | None, people: set[str],
) -> str | None:
    """An Admin sets (or, with ``owner=None``, clears) the person a client belongs to.

    Returns the previous owner. Admins can preassign a tenant-scoped SSO
    username before its first sign-in. A person identity itself is never an
    OAuth agent.
    """
    if not access.can_manage_identity_owners():
        raise IdentityForbiddenError("Only an Admin assigns an agent's owner")
    if client_id in people:
        raise IdentityConflictError("This identity is a person, not an agent")
    if owner is not None and owner == client_id:
        raise IdentityConflictError("An agent cannot be assigned to itself")
    if owner is not None and owner not in people:
        raise IdentityConflictError("The owner is not a verified person in this tenant")
    tenant = access.principal.tenant_id
    binding = await identity_queries.owner_binding(session, tenant, client_id, lock=True)
    previous = binding.owner if binding is not None else None
    if previous == owner:
        return previous
    if binding is None:
        await _insert(session, tenant, client_id, owner)
    elif owner is None:
        await session.delete(binding)
        await session.flush()
    else:
        binding.owner = owner
        await session.flush()
    _audit(session, access, "identity.owner_changed", client_id, owner or previous,
           {"previous_owner": previous, "owner": owner})
    return previous


async def link_identity(session: AsyncSession, access: Access, *, client_id: str, people: set[str]) -> None:
    """A person links an existing, unowned agent to themselves.

    The transport proves first that the person holds the agent's credentials
    (an active key of that client in this tenant). An agent that already has
    an owner is not taken over; an Admin reassigns it instead.
    """
    if access.principal.role != "user":
        raise IdentityForbiddenError("Agents are linked by the person who runs them")
    if client_id in people:
        raise IdentityConflictError("This identity is a person, not an agent")
    tenant = access.principal.tenant_id
    binding = await identity_queries.owner_binding(session, tenant, client_id, lock=True)
    if binding is not None:
        raise IdentityConflictError("This agent already belongs to someone; ask an Admin to reassign it")
    await _insert(session, tenant, client_id, access.principal.username)
    _audit(session, access, "identity.linked", client_id, access.principal.username, {})


def record_identity_event(session: AsyncSession, access: Access, event_type: str, client_id: str,
                          owner: str | None, details: dict | None = None) -> None:
    """Audit a change the auth service made (suspend, resume, key issued or revoked).

    The auth service commits its own change first; this records it in the
    audit log in the caller's transaction.
    """
    _audit(session, access, event_type, client_id, owner, details or {})


async def _insert(session, tenant: str, client_id: str, owner: str) -> None:
    """Create the binding; a binding created meanwhile by someone else is a conflict, not a crash."""
    try:
        async with session.begin_nested():
            session.add(AgentOwner(tenant_id=tenant, client_id=client_id, owner=owner))
            await session.flush()
    except IntegrityError:
        raise IdentityConflictError("This agent was just bound to someone else; reload and try again") from None


def _audit(session, access: Access, event_type: str, client_id: str, owner: str | None, details: dict) -> None:
    stage_event(session, actor_id=access.principal.username, tenant_id=access.principal.tenant_id,
                event_type=event_type, scope="identity", owner_id=owner or access.principal.username,
                memory_id=None, metadata={"client_id": client_id, **details})
