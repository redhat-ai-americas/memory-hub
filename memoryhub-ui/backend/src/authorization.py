"""Human dashboard authorization, separate from MCP token scopes.

Identity and entitlement are resolved in ``src.identity``; this module
decides data access. The OpenShift OAuth sidecar authenticates the human;
the application is bound to loopback in the deployment and the identity
provider also rejects direct calls to the application port.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from memoryhub_core.authorization.human import ADMIN_MODERATION_SCOPES, Principal
from memoryhub_core.authorization.human import Access as HumanAccess
from memoryhub_core.models.memory import MemoryNode
from memoryhub_core.queries.identities import load_human_grants
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import Settings, get_settings
from src.database import get_db
from src.human_identity import profile_for
from src.identity import entitlement_resolver_for, identity_provider_for

logger = logging.getLogger(__name__)

async def get_principal(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Principal:
    """Identity first, then entitlement; data access is decided later by ``Access``."""
    problem = settings.identity_problem()
    if problem:
        raise HTTPException(status_code=503, detail=problem)
    authn = await identity_provider_for(settings).authenticate(request)
    role = await entitlement_resolver_for(settings).resolve(authn)
    if role not in ("user", "admin"):
        raise HTTPException(status_code=403, detail="Unsupported dashboard role")
    user_id = None
    if settings.ui_role_source == "openshift-rbac":
        # Just-in-time profile of a person who has already been admitted;
        # refused when the username belongs to a different account.
        try:
            profile = await profile_for(db, settings.ui_tenant_id, authn.identity, refresh=authn.fresh)
        except SQLAlchemyError:
            logger.exception("Could not read the dashboard profile of %r", authn.identity.username)
            raise HTTPException(status_code=503, detail="Profile store unavailable") from None
        user_id = profile.id
    return Principal(username=authn.identity.username, role=role, tenant_id=settings.ui_tenant_id,
                     user_id=user_id)


class Access(HumanAccess):
    """HTTP denial mapping around the shared Core human policy."""

    def forbid_person_filter(self, *values) -> None:
        if not self.sees_individual_activity and any(values):
            raise HTTPException(status_code=403, detail="Per-person filters are not available to admins")

    def require_read(self, node: MemoryNode) -> None:
        if not self.can_read(node):
            raise HTTPException(status_code=404, detail="Memory not found")

    def require_delete(self, node: MemoryNode) -> None:
        if not self.can_delete(node):
            raise HTTPException(status_code=403, detail="Memory delete forbidden")


async def get_access(
    principal: Annotated[Principal, Depends(get_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Access:
    if principal.role not in ("user", "admin"):
        raise HTTPException(status_code=403, detail="Unsupported dashboard role")
    scopes = {s.strip() for s in settings.ui_admin_moderation_scopes.split(",") if s.strip()}
    scopes &= ADMIN_MODERATION_SCOPES
    write_scopes = {s.strip() for s in settings.ui_admin_write_scopes.split(",") if s.strip()}
    access = Access(
        principal=principal,
        moderation_scopes=scopes,
        admin_write_scopes=write_scopes,
    )
    return await load_human_grants(db, access)


AccessDep = Annotated[Access, Depends(get_access)]
