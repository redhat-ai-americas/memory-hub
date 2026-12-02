"""Dashboard account projection and profile controls."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from memoryhub_core.queries.human_identity import tenant_profiles
from memoryhub_core.services.dashboard_access import SelfRoleChangeError, set_dashboard_role
from memoryhub_core.services.human_accounts import (
    AccountNotFoundError,
    AccountSelfChangeError,
    set_account_disabled,
)
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from src.access_admin import assignments_from_bindings, kube_client_for
from src.access_grants import GrantConflictError, KubeRoleGrantGateway
from src.authorization import Principal, get_principal
from src.config import Settings, get_settings
from src.database import get_db
from src.kube import KubeUnauthenticated, KubeUnavailable

router = APIRouter()


class AccountRow(BaseModel):
    id: str | None
    username: str
    role: Literal["admin", "user"] | None
    status: Literal["active", "disabled", "not_signed_in"]
    role_source: Literal["direct", "external", "profile", "lists"]
    last_sign_in: None = None  # Per-person activity is private under #667.


class AccountsResponse(BaseModel):
    items: list[AccountRow]
    group_grants: list[dict[str, str]]
    note: str


class AccountStatusUpdate(BaseModel):
    status: Literal["active", "disabled"]


class DirectRoleUpdate(BaseModel):
    role: Literal["admin", "user"]


class AccountPolicy(BaseModel):
    signup_mode: Literal["rbac", "lists"]
    admin_personal_content: Literal["never"] = "never"
    group_membership_managed_by: Literal["openshift"] = "openshift"


def require_admin(principal: Principal) -> None:
    if principal.role != "admin":
        raise HTTPException(status_code=403, detail="Admin role required")


@router.get("/api/accounts/policy", response_model=AccountPolicy)
async def account_policy(
    principal: Annotated[Principal, Depends(get_principal)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AccountPolicy:
    require_admin(principal)
    return AccountPolicy(signup_mode="rbac" if settings.ui_role_source == "openshift-rbac" else "lists")


@router.get("/api/accounts", response_model=AccountsResponse)
async def accounts(
    principal: Annotated[Principal, Depends(get_principal)],
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AccountsResponse:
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
            role_source=("external" if username in external_users else "direct")
            if source == "direct" and username in direct else (
                source if username in direct else "profile"
            ),
        ))
    return AccountsResponse(
        items=items, group_grants=group_grants,
        note="Group members and cluster-wide grants are not expanded. Individual activity is hidden.",
    )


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
