"""Agents, identities and API keys over HTTP.

Thin routes. Clients and keys live in the auth service (its admin API, via
``routes._admin_request``); who an agent belongs to and who may see its
activity are decided in Core (``services.identities``,
``queries.identities``, ``Access``). Nothing here builds SQL.

- ``GET  /api/identities``: a User's agents or the Admin's narrow identity
  directory (status, last call and acts-for metadata). ``?status=`` filters.
- ``GET  /api/identities/{client_id}``: a User's identity and 24-hour activity;
  an Admin receives only the same narrow directory projection.
  Memory roles are added for Admins through a separate Core query.
- ``PUT  /api/identities/{client_id}/owner``: an Admin assigns, changes or
  clears the owner.
- ``POST /api/identities/link``: a User links an unowned agent by showing
  one of its API keys.
- ``GET  /api/clients/{client_id}/keys``, ``POST .../keys``,
  ``POST .../keys/{key_id}/revoke``: stand-alone API keys.

An Admin's directory list is a narrow metadata exception: it includes status,
last call and who an identity acts for. Detail, keys and memory endpoints
continue to hide personal activity and content (#667).
"""

from __future__ import annotations

import logging
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from memoryhub_core.exceptions import IdentityConflictError, IdentityForbiddenError
from memoryhub_core.queries import identities as identity_queries
from memoryhub_core.queries import identity_roles as role_queries
from memoryhub_core.queries.human_identity import active_usernames
from memoryhub_core.services import identities as identity_service
from memoryhub_core.services import identity_roles as role_service
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src import routes as auth_proxy
from src.authorization import Access, AccessDep
from src.config import Settings, get_settings
from src.database import get_db
from src.identity_views import STALE_AFTER, admin_directory_view, identity_view, people

router = APIRouter()
log = logging.getLogger(__name__)
DbDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
Status = Literal["new", "active", "stale", "revoked"]
RoleName = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[a-z][a-z0-9_.:-]*$")]


class OwnerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner: str | None = Field(default=None, min_length=1, max_length=255)


class LinkBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_key: str = Field(min_length=1, max_length=255)


class NewKeyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=255)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class NewIssuerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    issuer: str = Field(min_length=1, max_length=2048, pattern=r"^https://")
    audience: str = Field(min_length=1, max_length=255)
    jwks: dict


class VerifyIssuerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proof_token: str = Field(min_length=1)


def _require_issuer_admin(access: Access) -> None:
    if access.principal.role != "admin":
        raise HTTPException(status_code=403, detail="Only platform admins manage trusted issuers")


@router.get("/api/clients/policy")
async def client_policy_view(settings: SettingsDep, access: AccessDep):
    response = await auth_proxy._admin_request(settings, "GET", "/admin/client-policy",
                                               tenant_id=access.principal.tenant_id)
    return {**response.json(), **auth_proxy._client_capabilities(access)}


@router.get("/api/clients/issuers")
async def issuer_list(settings: SettingsDep, access: AccessDep):
    _require_issuer_admin(access)
    response = await auth_proxy._admin_request(settings, "GET", "/admin/issuers",
                                               tenant_id=access.principal.tenant_id)
    return {"items": response.json()}


@router.post("/api/clients/issuers", status_code=201)
async def issuer_create(body: NewIssuerBody, settings: SettingsDep, access: AccessDep):
    _require_issuer_admin(access)
    response = await auth_proxy._admin_request(settings, "POST", "/admin/issuers",
        json_body={**body.model_dump(), "tenant_id": access.principal.tenant_id,
                   "actor_id": access.principal.username})
    return response.json()


@router.post("/api/clients/issuers/{issuer_id}/verify")
async def issuer_verify(issuer_id: str, body: VerifyIssuerBody, settings: SettingsDep, access: AccessDep):
    _require_issuer_admin(access)
    response = await auth_proxy._admin_request(settings, "POST",
        f"/admin/issuers/{quote(issuer_id, safe='')}/verify",
        json_body={"tenant_id": access.principal.tenant_id, "actor_id": access.principal.username,
                   "proof_token": body.proof_token})
    return response.json()


@router.post("/api/clients/issuers/{issuer_id}/disable")
async def issuer_disable(issuer_id: str, settings: SettingsDep, access: AccessDep):
    _require_issuer_admin(access)
    response = await auth_proxy._admin_request(settings, "POST",
        f"/admin/issuers/{quote(issuer_id, safe='')}/disable",
        json_body={"tenant_id": access.principal.tenant_id, "actor_id": access.principal.username})
    return response.json()


async def _known_people(db: AsyncSession, settings: Settings, tenant_id: str) -> set[str]:
    if settings.ui_role_source == "openshift-rbac":
        return await active_usernames(db, tenant_id)
    return people(settings)


def _key_view(access: Access, client: dict, key: dict) -> dict:
    """A key as this viewer may see it.

    Last use is the identity's activity, and who issued or revoked a key of a
    user agent is usually its owner, whose name stays in the auth service
    (#738). Where the viewer may not see the identity's activity, both are
    hidden; the viewer's own name is always kept, since it reveals nothing.
    """
    visible = access.can_see_identity_activity(client["client_id"], client.get("identity_type"))
    if visible:
        return dict(key)
    me = access.principal.username

    def person(name):
        return name if name == me else None

    return {**key, "last_used_at": None,
            "created_by": person(key.get("created_by")), "revoked_by": person(key.get("revoked_by"))}


async def _clients(settings: Settings, access: Access) -> list[dict]:
    owner = access.principal.username if access.principal.role == "user" else None
    response = await auth_proxy._admin_request(settings, "GET", "/admin/clients",
                                               tenant_id=access.principal.tenant_id, owner=owner)
    return [c for c in response.json() if c.get("tenant_id") == access.principal.tenant_id
            and (owner is None or c.get("client_id") in access.agents)]


async def _client(settings: Settings, access: Access, client_id: str, *, own: bool = False) -> dict:
    """One tenant client; a User (or ``own``) only reaches clients bound to them."""
    owner = access.principal.username if (own or access.principal.role == "user") else None
    if owner is not None and client_id not in access.agents:
        raise HTTPException(status_code=404, detail="Client not found")
    response = await auth_proxy._admin_request(settings, "GET", f"/admin/clients/{quote(client_id, safe='')}",
                                               tenant_id=access.principal.tenant_id, owner=owner)
    client = response.json()
    if client.get("tenant_id") != access.principal.tenant_id:
        raise HTTPException(status_code=404, detail="Client not found")
    return client


@router.get("/api/identities")
async def list_identities(db: DbDep, settings: SettingsDep, access: AccessDep, status: Status | None = None,
                          identity_type: Annotated[Literal["user", "service"] | None, Query(alias="type")] = None):
    clients = await _clients(settings, access)
    if access.principal.role == "admin":
        items = [admin_directory_view(client) for client in clients]
    else:
        items = [identity_view(access, client) for client in clients]
    if status:
        items = [i for i in items if i["status"] == status]
    if identity_type:
        items = [i for i in items if i["identity_type"] == identity_type]
    roles = await role_queries.roles_for_subjects(
        db, access.principal.tenant_id, [item["client_id"] for item in items]
    )
    items = [{**item, "roles": roles[item["client_id"]]} for item in items]
    service_api_keys = None
    if access.principal.role == "admin":
        # The auth service owns key storage and its service-only count.
        response = await auth_proxy._admin_request(
            settings, "GET", "/admin/service-keys?limit=1&offset=0",
            tenant_id=access.principal.tenant_id,
        )
        service_api_keys = response.json()["total"]
    return {"items": items, "stale_after_days": STALE_AFTER.days,
            "service_api_keys": service_api_keys}


@router.get("/api/identities/{client_id}")
async def identity_detail(client_id: str, db: DbDep, settings: SettingsDep, access: AccessDep):
    client = await _client(settings, access, client_id)
    if access.principal.role == "admin":
        return {**admin_directory_view(client),
                "roles": await role_queries.roles_for_subject(db, access.principal.tenant_id, client_id)}
    view = identity_view(access, client)
    activity = None
    if access.can_see_identity_activity(client_id, client.get("identity_type")):
        activity = await identity_queries.identity_activity(db, access.principal.tenant_id, client_id)
    return {**view, "activity_24h": activity,
            "roles": await role_queries.roles_for_subject(db, access.principal.tenant_id, client_id)}


@router.get("/api/roles")
async def list_role_scopes(db: DbDep, access: AccessDep,
                           subject: list[str] = Query(default=[])):
    """Named memory roles known in this tenant; these do not grant dashboard admin access."""
    if subject and access.principal.role != "admin":
        raise HTTPException(status_code=403, detail="Only platform admins inspect other identities' role grants")
    if len(subject) > 200 or any(not name or len(name) > 255 for name in subject):
        raise HTTPException(status_code=422, detail="Up to 200 identity names are allowed")
    roles = await role_queries.role_directory(db, access.principal.tenant_id)
    subject_roles = await role_queries.roles_for_subjects(
        db, access.principal.tenant_id, list(dict.fromkeys(subject))
    ) if subject else {}
    return {"items": [role["name"] for role in roles],
            "roles": roles if access.principal.role == "admin" else [],
            "subject_roles": subject_roles}


@router.get("/api/identities/{client_id}/roles")
async def identity_roles(client_id: str, db: DbDep, settings: SettingsDep, access: AccessDep):
    await _client(settings, access, client_id)
    return {"items": await role_queries.roles_for_subject(db, access.principal.tenant_id, client_id)}


@router.put("/api/identities/{client_id}/roles/{role}")
async def assign_identity_role(client_id: str, role: RoleName, db: DbDep, settings: SettingsDep, access: AccessDep):
    if access.principal.role != "admin":
        raise HTTPException(status_code=403, detail="Only platform admins manage agent role grants")
    client = await _client(settings, access, client_id)
    try:
        changed = await role_service.assign(db, access, subject_id=client_id, subject_kind="client",
                                            role=role, owner=client.get("owner"))
        await db.commit()
    except role_service.RoleGrantConflictError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception:
        await db.rollback()
        raise
    items = await role_queries.roles_for_subject(db, access.principal.tenant_id, client_id)
    return {"changed": changed, "items": items}


@router.delete("/api/identities/{client_id}/roles/{role}")
async def revoke_identity_role(client_id: str, role: RoleName, db: DbDep, settings: SettingsDep, access: AccessDep):
    if access.principal.role != "admin":
        raise HTTPException(status_code=403, detail="Only platform admins manage agent role grants")
    client = await _client(settings, access, client_id)
    try:
        changed = await role_service.revoke(db, access, subject_id=client_id, subject_kind="client",
                                            role=role, owner=client.get("owner"))
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    items = await role_queries.roles_for_subject(db, access.principal.tenant_id, client_id)
    return {"changed": changed, "items": items}


def _validate_username(username: str) -> None:
    if not username or len(username) > 255 or any(char in username for char in "\r\n\x00/"):
        raise HTTPException(status_code=422, detail="Invalid username")


async def _change_person_role(username: str, role: str, db: AsyncSession, access: Access, *, revoke: bool):
    if access.principal.role != "admin":
        raise HTTPException(status_code=403, detail="Only platform admins manage memory-role grants")
    _validate_username(username)
    try:
        operation = role_service.revoke if revoke else role_service.assign
        changed = await operation(
            db,
            access,
            subject_id=username,
            subject_kind="person",
            role=role,
            owner=username,
        )
        await db.commit()
    except role_service.RoleGrantConflictError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception:
        await db.rollback()
        raise
    return {"changed": changed,
            "items": await role_queries.roles_for_subject(db, access.principal.tenant_id, username)}


@router.put("/api/people/{username}/roles/{role}")
async def assign_person_role(username: str, role: RoleName, db: DbDep, access: AccessDep):
    return await _change_person_role(username, role, db, access, revoke=False)


@router.delete("/api/people/{username}/roles/{role}")
async def revoke_person_role(username: str, role: RoleName, db: DbDep, access: AccessDep):
    return await _change_person_role(username, role, db, access, revoke=True)


@router.put("/api/identities/{client_id}/owner")
async def set_owner(client_id: str, body: OwnerBody, db: DbDep, settings: SettingsDep, access: AccessDep):
    if not access.can_manage_identity_owners():
        raise HTTPException(status_code=403, detail="Only an Admin assigns an agent's owner")
    client = await _client(settings, access, client_id)
    try:
        await identity_service.assign_owner(
            db, access, client_id=client_id, owner=body.owner,
            people=await _known_people(db, settings, access.principal.tenant_id),
        )
        await db.commit()
    except IdentityConflictError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception:
        await db.rollback()
        raise
    return identity_view(access, {**client, "owner": body.owner})


@router.post("/api/identities/link")
async def link_identity(body: LinkBody, db: DbDep, settings: SettingsDep, access: AccessDep):
    if access.principal.role != "user":
        raise HTTPException(status_code=403, detail="Agents are linked by the person who runs them")
    proof = await auth_proxy._admin_request(settings, "POST", "/admin/verify-api-key",
                                            json_body={"api_key": body.api_key,
                                                       "tenant_id": access.principal.tenant_id})
    client_id = proof.json()["client_id"]
    try:
        await identity_service.link_identity(
            db, access, client_id=client_id,
            people=await _known_people(db, settings, access.principal.tenant_id),
        )
        await db.commit()
    except (IdentityConflictError, IdentityForbiddenError) as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception:
        await db.rollback()
        raise
    linked = await auth_proxy._admin_request(settings, "GET", f"/admin/clients/{quote(client_id, safe='')}",
                                             tenant_id=access.principal.tenant_id, owner=access.principal.username)
    # Grants are loaded per request; this response already reflects the new binding.
    return {**identity_view(access, linked.json()), "owned": True}


@router.get("/api/clients/{client_id}/keys")
async def list_keys(client_id: str, settings: SettingsDep, access: AccessDep):
    client = await _client(settings, access, client_id)
    owner = access.principal.username if access.principal.role == "user" else None
    response = await auth_proxy._admin_request(settings, "GET", f"/admin/clients/{quote(client_id, safe='')}/keys",
                                               tenant_id=access.principal.tenant_id, owner=owner)
    return {"items": [_key_view(access, client, key) for key in response.json()]}


@router.get("/api/clients/service-keys")
async def list_service_keys(settings: SettingsDep, access: AccessDep,
                            limit: int = Query(default=50, ge=1, le=100),
                            offset: int = Query(default=0, ge=0)):
    """Tenant-wide service keys; personal agent keys never enter this page."""
    if access.principal.role != "admin":
        raise HTTPException(status_code=403, detail="Only an Admin lists service keys")
    response = await auth_proxy._admin_request(
        settings, "GET", f"/admin/service-keys?limit={limit}&offset={offset}",
        tenant_id=access.principal.tenant_id,
    )
    page = response.json()
    me = access.principal.username
    return {**page, "items": [
        {**key,
         "created_by": key.get("created_by") if key.get("created_by") == me else None,
         "revoked_by": key.get("revoked_by") if key.get("revoked_by") == me else None}
        for key in page["items"]
    ]}


@router.post("/api/clients/{client_id}/keys", status_code=201)
async def issue_key(client_id: str, body: NewKeyBody, db: DbDep, settings: SettingsDep,
                    access: AccessDep, http_response: Response):
    # Only the agent's owner holds its credentials; an Admin issues keys for their own clients only.
    client = await _client(settings, access, client_id, own=True)
    response = await auth_proxy._admin_request(
        settings, "POST", f"/admin/clients/{quote(client_id, safe='')}/keys",
        json_body={**body.model_dump(), "created_by": access.principal.username},
        tenant_id=access.principal.tenant_id, owner=access.principal.username,
    )
    key = response.json()
    await _project_key_event(db, access, http_response, "identity.key_issued", client_id,
                             client.get("owner"), key)
    return key


async def _project_key_event(db: AsyncSession, access: Access, response: Response, event_type: str,
                             client_id: str, owner: str | None, key: dict) -> None:
    """Project the auth-owned audit event into Core activity when available.

    The auth service committed the key and its authoritative security event
    together. A failed Core projection cannot undo that commit or lose a newly
    issued plaintext key, so the HTTP response must still reflect the change.
    """
    try:
        identity_service.record_identity_event(db, access, event_type, client_id, owner,
                                               {"key_id": key["id"], "prefix": key["prefix"]})
        await db.commit()
    except Exception:
        await db.rollback()
        response.headers["X-Identity-Audit-Projection"] = "failed"
        log.exception("Core identity audit projection failed for %s", event_type)


@router.post("/api/clients/{client_id}/keys/{key_id}/revoke")
async def revoke_key(client_id: str, key_id: str, db: DbDep, settings: SettingsDep,
                     access: AccessDep, http_response: Response):
    # Revoking protects a tenant, so an Admin may revoke any client's key; a User only their own.
    client = await _client(settings, access, client_id)
    owner = access.principal.username if access.principal.role == "user" else None
    response = await auth_proxy._admin_request(
        settings, "POST", f"/admin/clients/{quote(client_id, safe='')}/keys/{quote(key_id, safe='')}/revoke",
        json_body={"revoked_by": access.principal.username}, tenant_id=access.principal.tenant_id, owner=owner,
    )
    key = response.json()
    await _project_key_event(db, access, http_response, "identity.key_revoked", client_id,
                             client.get("owner"), key)
    return _key_view(access, client, key)
