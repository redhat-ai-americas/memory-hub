"""Who changes shared state, and on what authority, independent of the transport.

Project governance is one Core service used by the dashboard, by MCP and by
the review queue. Each transport authenticates its caller its own way and
hands Core an ``ActorContext``:

- the dashboard (``from_access``): the person; the platform Admin role is
  what may administer projects;
- MCP (``for_agent``): the agent identity from its verified token; the
  ``memory:admin`` scope is what may administer projects;
- the review queue (``for_reviewer``): the reviewer, once
  ``Access.can_decide_request`` has authorized the decision; a project's
  managers decide access requests to it whatever their platform role.

Being allowed to administer is only the transport's half of the rule. Core
always rechecks the actor's live project role (owner or project manager)
under a row lock before it changes anything, so neither an Admin role nor a
token scope alone manages a project.
"""

from __future__ import annotations

from dataclasses import dataclass

from memoryhub_core.authorization.human import Access

AGENT_ADMIN_SCOPE = "memory:admin"


@dataclass(frozen=True)
class ActorContext:
    actor_id: str
    tenant_id: str
    # The transport lets this actor administer projects (dashboard Admin role or memory:admin scope).
    administers: bool
    # Recorded in the audit row: "dashboard", "mcp" or "review".
    via: str
    # Read policy for dashboard-only lookups (team visibility); None for agents.
    access: Access | None = None

    @classmethod
    def from_access(cls, access: Access) -> ActorContext:
        principal = access.principal
        return cls(actor_id=principal.username, tenant_id=principal.tenant_id,
                   administers=principal.role == "admin", via="dashboard", access=access)

    @classmethod
    def for_reviewer(cls, access: Access) -> ActorContext:
        """A reviewer applying a decision that ``Access.can_decide_request`` already allowed."""
        principal = access.principal
        return cls(actor_id=principal.username, tenant_id=principal.tenant_id, administers=True, via="review",
                   access=access)

    @classmethod
    def for_agent(cls, subject: str, tenant_id: str, scopes) -> ActorContext:
        return cls(actor_id=subject, tenant_id=tenant_id, administers=AGENT_ADMIN_SCOPE in set(scopes or ()),
                   via="mcp")
