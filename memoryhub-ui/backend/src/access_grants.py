"""OpenShift gateway for named dashboard user grants."""

import logging
from datetime import UTC, datetime
from hashlib import sha256

from src.kube import KubeClient, KubeConflict, KubeNotFound

ROLES = {"admin": "memoryhub-dashboard-admin", "user": "memoryhub-dashboard-user"}
MANAGED_LABEL = "memoryhub.io/managed-by"
log = logging.getLogger(__name__)


class GrantConflictError(ValueError):
    """A direct grant managed outside the dashboard cannot be changed here."""


def binding_name(username: str, role: str) -> str:
    digest = sha256(username.encode()).hexdigest()[:24]
    return f"memoryhub-direct-{role}-{digest}"


class KubeRoleGrantGateway:
    def __init__(self, client: KubeClient, namespace: str):
        self.client = client
        self.namespace = namespace

    async def ensure_invited_user(self, username: str, actor: str) -> None:
        """Grant only the invited user role; never replace an existing admin grant."""
        name = binding_name(username, "user")
        bindings = await self.client.role_bindings(self.namespace)
        for binding in bindings:
            if (binding.get("metadata") or {}).get("name") != name:
                continue
            if ((binding.get("metadata") or {}).get("labels") or {}).get(MANAGED_LABEL) == "dashboard" \
                    and any(s.get("kind") == "User" and s.get("name") == username
                            for s in binding.get("subjects") or []) \
                    and (binding.get("roleRef") or {}).get("name") == ROLES["user"]:
                return
            raise GrantConflictError("The invitation's role binding name is already in use")
        body = {
            "apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding",
            "metadata": {"name": name, "namespace": self.namespace,
                         "labels": {MANAGED_LABEL: "dashboard"},
                         "annotations": {"memoryhub.io/granted-by": actor,
                                         "memoryhub.io/granted-at": datetime.now(UTC).isoformat()}},
            "subjects": [{"kind": "User", "name": username, "apiGroup": "rbac.authorization.k8s.io"}],
            "roleRef": {"kind": "Role", "name": ROLES["user"], "apiGroup": "rbac.authorization.k8s.io"},
        }
        try:
            await self.client.create_role_binding(self.namespace, body)
        except KubeConflict as exc:
            # A retry after a crash may find a grant created by its first attempt.
            raise GrantConflictError("The invitation's role binding changed concurrently") from exc

    async def set_direct_role(self, username: str, role: str | None, actor: str) -> str | None:
        """Replace only bindings created by this dashboard, leaving external grants intact."""
        bindings = await self.client.role_bindings(self.namespace)
        mine: dict[str, dict] = {}
        for binding in bindings:
            role_name = (binding.get("roleRef") or {}).get("name")
            binding_role = next((key for key, value in ROLES.items() if value == role_name), None)
            if binding_role is None:
                continue
            subjects = binding.get("subjects") or []
            if not any(s.get("kind") == "User" and s.get("name") == username for s in subjects):
                continue
            meta = binding.get("metadata") or {}
            if (meta.get("labels") or {}).get(MANAGED_LABEL) != "dashboard":
                raise GrantConflictError("This person's direct grant is managed outside the dashboard")
            if meta.get("name") != binding_name(username, binding_role):
                raise GrantConflictError("This person's grant has an unexpected binding name")
            mine[binding_role] = binding
        old_role = "admin" if "admin" in mine else "user" if "user" in mine else None
        if old_role == role and len(mine) <= 1:
            return old_role
        created_new = bool(role and role not in mine)
        if created_new:
            body = {
                "apiVersion": "rbac.authorization.k8s.io/v1",
                "kind": "RoleBinding",
                "metadata": {
                    "name": binding_name(username, role),
                    "namespace": self.namespace,
                    "labels": {MANAGED_LABEL: "dashboard"},
                    "annotations": {
                        "memoryhub.io/granted-by": actor,
                        "memoryhub.io/granted-at": datetime.now(UTC).isoformat(),
                    },
                },
                "subjects": [{"kind": "User", "name": username, "apiGroup": "rbac.authorization.k8s.io"}],
                "roleRef": {"kind": "Role", "name": ROLES[role], "apiGroup": "rbac.authorization.k8s.io"},
            }
            try:
                await self.client.create_role_binding(self.namespace, body)
            except KubeConflict as exc:
                raise GrantConflictError("This person's grant changed concurrently") from exc
        try:
            for previous in mine:
                if previous != role:
                    try:
                        await self.client.delete_role_binding(self.namespace, binding_name(username, previous))
                    except KubeNotFound:
                        pass
        except Exception:
            if created_new and role is not None:
                try:
                    await self.client.delete_role_binding(self.namespace, binding_name(username, role))
                except Exception:
                    # Preserve the original error, but surface failed
                    # compensation for the grant reconciler and operators.
                    log.exception("Failed to compensate dashboard grant for %s (%s)", username, role)
            raise
        return old_role
