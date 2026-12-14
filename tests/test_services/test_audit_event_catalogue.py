"""Every audit event type written anywhere is named in the Core catalogue.

Readers (My activity, Overview, Memory detail, Audit & forensics, the
notification feed) select events by name, so a writer that invents a name
silently drops out of them. This test reads the source of every writer
(Core, MCP tools and the dashboard BFF) and fails on any event name the
catalogue does not list.
"""

import ast
import re
from pathlib import Path

from memoryhub_core.models import audit_events
from memoryhub_core.models.audit_events import EVENT_TYPES, OWNER_VISIBLE_EVENTS, USE_EVENTS

REPO = Path(__file__).resolve().parents[2]
WRITERS = [REPO / "src" / "memoryhub_core", REPO / "memory-hub-mcp" / "src", REPO / "memoryhub-ui" / "backend" / "src"]
EVENT_NAME = re.compile(rf"^({'|'.join(audit_events.DOMAIN_LABELS)})\.[a-z_]+$")
# Built as f"admin.{action}" from the dashboard's bulk moderation actions.
DYNAMIC = {"admin.quarantine", "admin.restore"}
DYNAMIC_PREFIXES = {"curation.scan_": ("queued", "started", "completed", "failed")}
# Tenant policy validation paths are not audit event names.
POLICY_FIELDS = {
    "curation.dreaming_schedule", "curation.age_trigger_days", "curation.size_trigger_records",
    "curation.auto_quarantine_score", "curation.compaction", "curation.compaction_preview",
    "curation.keep_provenance", "curation.org_compaction_approval",
    "retrieval.max_results", "retrieval.max_response_tokens", "retrieval.session_focus_weight",
    "retrieval.full_content_threshold", "retrieval.rerank",
    "retrieval.cache_optimized_ordering", "retrieval.realtime_push",
}


def _written_names() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for root in WRITERS:
        for path in root.rglob("*.py"):
            if path.name == "audit_events.py":
                continue
            for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and EVENT_NAME.match(node.value):
                    found.setdefault(node.value, []).append(f"{path.relative_to(REPO)}:{node.lineno}")
    return found


def test_every_written_event_type_is_in_the_catalogue():
    unknown = {name: where for name, where in _written_names().items()
               if name not in EVENT_TYPES and name not in POLICY_FIELDS and name not in DYNAMIC_PREFIXES}
    assert unknown == {}, f"Add these event types to memoryhub_core/models/audit_events.py: {unknown}"


def test_dynamic_moderation_events_are_catalogued():
    assert EVENT_TYPES.keys() >= DYNAMIC
    for prefix, states in DYNAMIC_PREFIXES.items():
        assert EVENT_TYPES.keys() >= {f"{prefix}{state}" for state in states}


def test_removed_personal_promotion_invitations_are_not_catalogued():
    removed_events = {"sharing.preference_changed", "sharing.invited", "sharing.revoked"}
    assert "sharing" not in audit_events.DOMAIN_LABELS
    assert not EVENT_TYPES.keys() & removed_events


def test_reading_sets_use_catalogued_names():
    for name in (*USE_EVENTS, *OWNER_VISIBLE_EVENTS, audit_events.SERVED_EVENT, audit_events.READ_EVENT):
        assert name in EVENT_TYPES, name


def test_catalogue_rows_are_complete():
    owners = {audit_events.MEMORY_OWNER, audit_events.ACTOR, audit_events.REQUESTER, audit_events.AGENT_PERSON,
              audit_events.ENTITY_OWNER}
    for row in audit_events.catalogue():
        assert row["owner"] in owners and row["label"] and row["domain_label"], row
