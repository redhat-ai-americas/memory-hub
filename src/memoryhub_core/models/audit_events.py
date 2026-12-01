"""The audit event catalogue: every ``audit_log.event_type`` MemoryHub writes.

One place names each event, says what ``owner_id`` means for it and groups
events for the screens that read them. Writers (Core services, MCP tools, BFF
adapters) use these names; readers (``queries.audit``: Memory detail, My
activity, Overview, Audit & forensics, and the notification feed) select by
the sets below. ``tests/test_services/test_audit_event_catalogue.py`` fails
when code writes an event type that is not listed here.

``owner_id`` is what makes an event someone's:

- ``memory_owner``: the owner of the memory (a person, an agent or a project);
- ``actor``: whoever acted (searches, sessions, project and team changes);
- ``requester``: the person who made the request;
- ``agent_person``: the person an agent belongs to, or the actor when it
  belongs to no one;
- ``entity_owner``: the owner of the knowledge-graph entity.

Some events name a domain that is not merged yet; they are listed so every
writer and reader agrees on the name before the code lands.
"""

from __future__ import annotations

from dataclasses import dataclass

MEMORY_OWNER = "memory_owner"
ACTOR = "actor"
REQUESTER = "requester"
AGENT_PERSON = "agent_person"
ENTITY_OWNER = "entity_owner"


@dataclass(frozen=True)
class EventType:
    name: str
    owner: str
    label: str

    @property
    def domain(self) -> str:
        return self.name.split(".", 1)[0]


DOMAIN_LABELS = {
    "memory": "Memories",
    "session": "Sessions",
    "admin": "Moderation",
    "project": "Projects",
    "team": "Teams",
    "request": "Requests",
    "sharing": "Personal sharing",
    "identity": "Agents & keys",
    "entity": "Entities",
    "retrieval": "Retrieval checks",
    "access": "Dashboard access",
    "connection": "Connection checks",
    "settings": "Settings",
    "curation": "Curation",
    "knowledge": "Knowledge",
    "dream": "Dreaming",
}

_EVENTS = (
    EventType("curation.rule_matched", MEMORY_OWNER, "Rule matched"),
    EventType("curation.scan_queued", ACTOR, "Curation scan queued"),
    EventType("curation.scan_started", ACTOR, "Curation scan started"),
    EventType("curation.scan_completed", ACTOR, "Curation scan completed"),
    EventType("curation.scan_failed", ACTOR, "Curation scan failed"),
    EventType("knowledge.document_created", ACTOR, "Document created"),
    EventType("knowledge.document_updated", ACTOR, "Document updated"),
    EventType("knowledge.document_deleted", ACTOR, "Document deleted"),
    EventType("knowledge.memory_extracted", MEMORY_OWNER, "Memory extracted from document"),
    EventType("knowledge.pack_created", ACTOR, "Context pack created"),
    EventType("knowledge.pack_updated", ACTOR, "Context pack updated"),
    EventType("knowledge.pack_deleted", ACTOR, "Context pack deleted"),
    EventType("dream.run_created", ACTOR, "Dreaming run created"),
    EventType("dream.settings_changed", ACTOR, "Dreaming settings changed"),
    EventType("dream.insight_decided", ACTOR, "Dreaming insight decided"),
    EventType("dream.memory_consolidated", MEMORY_OWNER, "Consolidated memory written"),
    # Memories (MCP tools, dashboard, lifecycle)
    EventType("memory.write", MEMORY_OWNER, "Write"),
    EventType("memory.update", MEMORY_OWNER, "Update"),
    EventType("memory.read", MEMORY_OWNER, "Read"),
    EventType("memory.delete", MEMORY_OWNER, "Delete"),
    EventType("memory.search", ACTOR, "Search"),
    EventType("memory.served", MEMORY_OWNER, "Served by search"),
    EventType("memory.relationship_created", MEMORY_OWNER, "Link"),
    EventType("memory.contradiction_reported", MEMORY_OWNER, "Contradiction report"),
    EventType("memory.contradiction_resolved", MEMORY_OWNER, "Contradiction resolved"),
    EventType("memory.contradiction_reopened", MEMORY_OWNER, "Contradiction reopened"),
    EventType("memory.restored", MEMORY_OWNER, "Deleted memory restored"),
    EventType("memory.hard_deleted", MEMORY_OWNER, "Memory removed permanently"),
    # Sessions (MCP)
    EventType("session.registered", ACTOR, "Session registered"),
    EventType("session.denied", ACTOR, "Session refused"),
    # Moderation by a platform Admin
    EventType("admin.quarantine", MEMORY_OWNER, "Memory quarantined"),
    EventType("admin.restore", MEMORY_OWNER, "Memory restored from quarantine"),
    EventType("admin.hard_delete", MEMORY_OWNER, "Memory hard-deleted by an Admin"),
    # Knowledge-graph entities (dashboard)
    EventType("entity.renamed", ENTITY_OWNER, "Entity renamed"),
    EventType("entity.updated", ENTITY_OWNER, "Entity details updated"),
    EventType("entity.merged", ENTITY_OWNER, "Entity merged"),
    # Projects
    EventType("project.created", ACTOR, "Project created"),
    EventType("project.settings_changed", ACTOR, "Project settings changed"),
    EventType("project.archived", ACTOR, "Project archived"),
    EventType("project.unarchived", ACTOR, "Project unarchived"),
    EventType("project.deleted", ACTOR, "Project deleted"),
    EventType("project.member_added", ACTOR, "Member added"),
    EventType("project.member_removed", ACTOR, "Member removed"),
    EventType("project.member_joined", ACTOR, "Joined a project"),
    EventType("project.member_left", ACTOR, "Left a project"),
    EventType("project.member_role_changed", ACTOR, "Project role changed"),
    EventType("project.campaign_enrolled", ACTOR, "Project enrolled in a campaign"),
    EventType("project.campaign_left", ACTOR, "Project left a campaign"),
    EventType("project.team_linked", ACTOR, "Team linked to a project"),
    EventType("project.team_unlinked", ACTOR, "Team unlinked from a project"),
    # Teams
    EventType("team.created", ACTOR, "Team created"),
    EventType("team.updated", ACTOR, "Team updated"),
    EventType("team.deleted", ACTOR, "Team deleted"),
    EventType("team.member_added", ACTOR, "Team member added"),
    EventType("team.member_removed", ACTOR, "Team member removed"),
    EventType("team.member_joined", ACTOR, "Joined a team"),
    EventType("team.member_left", ACTOR, "Left a team"),
    EventType("team.member_role_changed", ACTOR, "Team role changed"),
    # Requests and the review queue
    EventType("request.created", REQUESTER, "Request submitted"),
    EventType("request.withdrawn", REQUESTER, "Request withdrawn"),
    EventType("request.assigned", REQUESTER, "Request taken by a reviewer"),
    EventType("request.unassigned", REQUESTER, "Request handed back"),
    EventType("request.read", REQUESTER, "Request opened by a reviewer"),
    EventType("request.decided", REQUESTER, "Request decided"),
    # Owner-controlled invitations to propose publishing personal memories.
    EventType("sharing.preference_changed", ACTOR, "Promotion invitations changed"),
    EventType("sharing.invited", ACTOR, "Promotion invitation sent"),
    EventType("sharing.revoked", ACTOR, "Promotion invitation revoked"),
    # Agents, identities and API keys
    EventType("identity.linked", AGENT_PERSON, "Agent linked to its person"),
    EventType("identity.owner_changed", AGENT_PERSON, "Agent owner changed"),
    EventType("identity.suspended", AGENT_PERSON, "Agent suspended"),
    EventType("identity.resumed", AGENT_PERSON, "Agent resumed"),
    EventType("identity.key_issued", AGENT_PERSON, "API key issued"),
    EventType("identity.key_revoked", AGENT_PERSON, "API key revoked"),
    EventType("identity.role_assigned", AGENT_PERSON, "Agent role assigned"),
    EventType("identity.role_revoked", AGENT_PERSON, "Agent role revoked"),
    # Direct dashboard role changes belong to the affected person.
    EventType("access.role_requested", REQUESTER, "Dashboard role change requested"),
    EventType("access.role_applied", REQUESTER, "Dashboard role change applied"),
    EventType("access.role_failed", REQUESTER, "Dashboard role change failed"),
    # Dashboard invitations are addressed to one verified SSO username.
    EventType("access.invitation_created", REQUESTER, "Dashboard invitation created"),
    EventType("access.invitation_revoked", REQUESTER, "Dashboard invitation revoked"),
    EventType("access.invitation_claimed", REQUESTER, "Dashboard invitation claimed"),
    EventType("access.invitation_accepted", REQUESTER, "Dashboard invitation accepted"),
    EventType("access.invitation_failed", REQUESTER, "Dashboard invitation grant failed"),
    EventType("connection.checked", ACTOR, "Connection checked"),
    # Saved retrieval checks and their runs
    EventType("retrieval.check_saved", ACTOR, "Retrieval check saved"),
    EventType("retrieval.check_updated", ACTOR, "Retrieval check updated"),
    EventType("retrieval.check_deleted", ACTOR, "Retrieval check deleted"),
    EventType("retrieval.check_run", ACTOR, "Retrieval checks run"),
    # Preferences and tenant settings (dashboard)
    EventType("settings.preferences_changed", ACTOR, "Preferences changed"),
    EventType("settings.tenant_changed", ACTOR, "Tenant settings changed"),
)

EVENT_TYPES: dict[str, EventType] = {event.name: event for event in _EVENTS}

# Reading sets. Usage: an agent was served a memory by search, then used it
# (read, updated, linked or reported it) within queries.audit.USE_WINDOW.
SERVED_EVENT = "memory.served"
READ_EVENT = "memory.read"
USE_EVENTS = ("memory.read", "memory.update", "memory.relationship_created", "memory.contradiction_reported")

# Events someone else performed that still appear in the owner's own activity:
# a reviewer opening or deciding their request, and an Admin binding, unbinding,
# suspending or revoking a key of their agent. Nothing else done by others does.
OWNER_VISIBLE_EVENTS = (
    "request.read",
    "request.decided",
    "identity.owner_changed",
    "identity.suspended",
    "identity.resumed",
    "identity.key_revoked",
)


def is_known(event_type: str) -> bool:
    return event_type in EVENT_TYPES


def catalogue() -> list[dict]:
    """The catalogue as plain rows, for the dashboard's filters and labels."""
    return [
        {"name": e.name, "domain": e.domain, "domain_label": DOMAIN_LABELS[e.domain], "label": e.label,
         "owner": e.owner}
        for e in _EVENTS
    ]
