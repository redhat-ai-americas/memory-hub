"""Dashboard account projection, profile controls and SSO invitations."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from memoryhub_core.queries import dashboard_invites as invite_queries
from memoryhub_core.queries.human_identity import tenant_profiles
from memoryhub_core.queries.identity_directory import last_calls_by_actor
from memoryhub_core.services import dashboard_invites as invite_service
from memoryhub_core.services.dashboard_access import SelfRoleChangeError, set_dashboard_role
from memoryhub_core.services.human_accounts import (
    AccountNotFoundError,
    AccountSelfChangeError,
    set_account_disabled,
)
from memoryhub_core.services.human_identity import HumanIdentityRefusedError, check_profile_claim
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.access_admin import assignments_from_bindings, kube_client_for
from src.access_grants import GrantConflictError, KubeRoleGrantGateway
from src.authorization import Principal, get_principal
from src.config import Settings, get_settings
from src.database import get_db
from src.identity import identity_provider_for, rbac_adapter_for
from src.kube import KubeUnauthenticated, KubeUnavailable

router = APIRouter()


class AccountRow(BaseModel):
    id: str | None
    username: str
    role: Literal["admin", "user"] | None
    status: Literal["active", "disabled", "not_signed_in"]
    role_source: Literal["direct", "external", "profile", "lists"]
    display_name: str | None = None
    last_sign_in: None = None  # Per-person activity is private under #667.


class IdentityDirectoryPerson(BaseModel):
    username: str
    display_name: str | None
    status: Literal["active", "disabled", "not_signed_in"]
    last_call: datetime | None


class AccountsResponse(BaseModel):
    items: list[AccountRow]
    group_grants: list[dict[str, str]]
    note: str


class AccountStatusUpdate(BaseModel):
    status: Literal["active", "disabled"]


class DirectRoleUpdate(BaseModel):
    role: Literal["admin", "user"]


class NewInvitation(BaseModel):
    username: str = Field(min_length=1, max_length=255)


class AcceptInvitation(BaseModel):
    code: str = Field(min_length=32, max_length=128)


class AccountPolicy(BaseModel):
    signup_mode: Literal["rbac", "lists"]
    admin_personal_content: Literal["never"] = "never"
    group_membership_managed_by: Literal["openshift"] = "openshift"


def require_admin(principal: Principal) -> None:
    if principal.role != "admin":
        raise HTTPException(status_code=403, detail="Admin role required")


def _invitation_view(row) -> dict:
    return {"id": str(row.id), "username": row.target_username,
            "created_at": row.created_at, "expires_at": row.expires_at, "state": row.state,
            "accepted_at": row.accepted_at}


@router.get("/api/accounts/invites")
async def list_invitations(principal: Annotated[Principal, Depends(get_principal)],
                           db: Annotated[AsyncSession, Depends(get_db)]):
    require_admin(principal)
    return {"items": [_invitation_view(row) for row in
                      await invite_queries.list_for_tenant(db, principal.tenant_id)]}


@router.post("/api/accounts/invites", status_code=201)
async def create_invitation(body: NewInvitation, principal: Annotated[Principal, Depends(get_principal)],
                            settings: Annotated[Settings, Depends(get_settings)],
                            db: Annotated[AsyncSession, Depends(get_db)]):
    require_admin(principal)
    if settings.ui_role_source != "openshift-rbac":
        raise HTTPException(status_code=409, detail="Invitations require OpenShift RBAC")
    try:
        row, code = await invite_service.create(db, tenant_id=principal.tenant_id,
                                                actor=principal.username, target_username=body.username)
        await db.commit()
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception:
        await db.rollback()
        raise
    return {**_invitation_view(row), "code": code}


@router.delete("/api/accounts/invites/{invite_id}", status_code=204)
async def revoke_invitation(invite_id: uuid.UUID, principal: Annotated[Principal, Depends(get_principal)],
                            db: Annotated[AsyncSession, Depends(get_db)]):
    require_admin(principal)
    try:
        await invite_service.revoke(db, tenant_id=principal.tenant_id,
                                    actor=principal.username, invite_id=invite_id)
        await db.commit()
    except invite_service.InviteUnavailableError as exc:
        await db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except Exception:
        await db.rollback()
        raise


@router.post("/api/invitations/accept")
async def accept_invitation(body: AcceptInvitation, request: Request,
                            settings: Annotated[Settings, Depends(get_settings)],
                            db: Annotated[AsyncSession, Depends(get_db)]):
    """Authenticate the SSO person before they have a dashboard RBAC role."""
    if settings.ui_role_source != "openshift-rbac":
        raise HTTPException(status_code=409, detail="Invitations require OpenShift RBAC")
    problem = settings.identity_problem()
    if problem:
        raise HTTPException(status_code=503, detail=problem)
    authn = await identity_provider_for(settings).authenticate(request)
    username = authn.identity.username
    tenant = settings.ui_tenant_id
    try:
        await check_profile_claim(db, tenant, issuer=authn.identity.issuer,
                                  subject=authn.identity.subject, username=username)
    except HumanIdentityRefusedError as exc:
        await db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from None
    try:
        row = await invite_service.claim(db, tenant_id=tenant, username=username, token=body.code)
        invite_id, inviter, claimed_at = row.id, row.created_by, row.claimed_at
        await db.commit()
    except invite_service.InviteUnavailableError as exc:
        await db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except invite_service.InviteBusyError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception:
        await db.rollback()
        raise
    gateway = KubeRoleGrantGateway(kube_client_for(settings), settings.rbac_namespace())
    try:
        await gateway.ensure_invited_user(username, inviter)
    except (GrantConflictError, KubeUnavailable, KubeUnauthenticated) as exc:
        await invite_service.finish(db, tenant_id=tenant, username=username, invite_id=invite_id,
                                    claimed_at=claimed_at, granted=False)
        await db.commit()
        raise HTTPException(status_code=409 if isinstance(exc, GrantConflictError) else 503,
                            detail="Invitation grant could not be applied") from None
    try:
        await invite_service.finish(db, tenant_id=tenant, username=username, invite_id=invite_id,
                                    claimed_at=claimed_at, granted=True)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    if authn.credential_digest:
        rbac_adapter_for(settings).invalidate(authn.credential_digest)
    return {"accepted": True, "role": "user"}


@router.get("/api/accounts/policy", response_model=AccountPolicy)
async def account_policy(
    principal: Annotated[Principal, Depends(get_principal)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AccountPolicy:
    require_admin(principal)
    return AccountPolicy(signup_mode="rbac" if settings.ui_role_source == "openshift-rbac" else "lists")


async def _accounts_response(principal: Principal, settings: Settings, db: AsyncSession) -> AccountsResponse:
    require_admin(principal)
    profiles = await tenant_profiles(db, principal.tenant_id)
    by_name = {profile.username: profile for profile in profiles}
    group_grants: list[dict[str, str]] = []
    if settings.ui_role_source == "lists":
        admins, users = settings.human_access()
        direct = {name: ("admin" if name in admins else "user") for name in admins | users}
        source: Literal["direct", "lists"] = "lists"
    else:
        try:
            bindings = await kube_client_for(settings).role_bindings(settings.rbac_namespace())
        except (KubeUnavailable, KubeUnauthenticated):
            raise HTTPException(status_code=503, detail="Access assignments unavailable") from None
        assignments = assignments_from_bindings(bindings)
        direct = {}
        managed_names = {
            (binding.get("metadata") or {}).get("name")
            for binding in bindings
            if ((binding.get("metadata") or {}).get("labels") or {}).get("memoryhub.io/managed-by")
            == "dashboard"
        }
        external_users = set()
        for assignment in assignments:
            if assignment.kind == "User":
                if assignment.role == "admin" or assignment.name not in direct:
                    direct[assignment.name] = assignment.role
                if assignment.binding not in managed_names:
                    external_users = external_users | {assignment.name}
            elif assignment.kind == "Group":
                group_grants.append({"group": assignment.name, "role": assignment.role})
        source = "direct"
    items = []
    for username in sorted(direct.keys() | by_name.keys()):
        profile = by_name.get(username)
        items.append(AccountRow(
            id=str(profile.id) if profile else None,
            username=username,
            role=direct.get(username),
            status="disabled" if profile and profile.disabled_at else (
                "active" if profile else "not_signed_in"
            ),
            display_name=profile.display_name if profile else None,
            role_source=("external" if username in external_users else "direct")
            if source == "direct" and username in direct else (
                source if username in direct else "profile"
            ),
        ))
    return AccountsResponse(
        items=items, group_grants=group_grants,
        note="Group members and cluster-wide grants are not expanded. Individual activity is hidden.",
    )


@router.get("/api/accounts", response_model=AccountsResponse)
async def accounts(
    principal: Annotated[Principal, Depends(get_principal)],
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AccountsResponse:
    return await _accounts_response(principal, settings, db)


@router.get("/api/accounts/identity-directory")
async def identity_directory(
    principal: Annotated[Principal, Depends(get_principal)],
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Admin table projection: account state and one last-call timestamp only."""
    require_admin(principal)
    response = await _accounts_response(principal, settings, db)
    last_calls = await last_calls_by_actor(
        db, principal.tenant_id, [item.username for item in response.items]
    )
    return {"items": [
        IdentityDirectoryPerson(
            username=item.username,
            display_name=item.display_name,
            status=item.status,
            last_call=last_calls.get(item.username),
        )
        for item in response.items
    ]}


@router.patch("/api/accounts/{profile_id}", status_code=204)
async def update_account_status(
    profile_id: str,
    body: AccountStatusUpdate,
    principal: Annotated[Principal, Depends(get_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    require_admin(principal)
    try:
        await set_account_disabled(
            db, tenant_id=principal.tenant_id, profile_id=profile_id,
            actor=principal.username, disabled=body.status == "disabled",
        )
    except AccountNotFoundError:
        raise HTTPException(status_code=404, detail="Account not found") from None
    except AccountSelfChangeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


async def _change_grant(
    username: str, role: str | None, principal: Principal, settings: Settings, db: AsyncSession,
) -> None:
    require_admin(principal)
    if settings.ui_role_source != "openshift-rbac":
        raise HTTPException(status_code=409, detail="Role changes require OpenShift RBAC mode")
    if not username or len(username) > 255 or any(c in username for c in "\r\n\x00/"):
        raise HTTPException(status_code=422, detail="Invalid username")
    gateway = KubeRoleGrantGateway(kube_client_for(settings), settings.rbac_namespace())
    try:
        await set_dashboard_role(
            db, gateway, tenant_id=principal.tenant_id,
            actor=principal.username, username=username, role=role,
        )
    except SelfRoleChangeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except GrantConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except (KubeUnavailable, KubeUnauthenticated):
        raise HTTPException(status_code=503, detail="Access grants cannot be changed right now") from None


@router.put("/api/accounts/grants/{username}", status_code=204)
async def grant_account(
    username: str,
    body: DirectRoleUpdate,
    principal: Annotated[Principal, Depends(get_principal)],
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    await _change_grant(username, body.role, principal, settings, db)


@router.delete("/api/accounts/grants/{username}", status_code=204)
async def revoke_account(
    username: str,
    principal: Annotated[Principal, Depends(get_principal)],
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    await _change_grant(username, None, principal, settings, db)
