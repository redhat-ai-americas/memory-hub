import type { Scope } from './session';

/**
 * Audit types shared by My activity (#718) and Audit & forensics (#732).
 * The event catalogue is the one in memoryhub_core.models.audit_events (#758),
 * served by `GET /api/audit/event-types`.
 */
export interface AuditEventType {
  name: string;
  domain: string;
  domain_label: string;
  label: string;
  /** Whose activity the event is: the memory owner, the actor, the requester… */
  owner: string;
}

export interface AuditCatalogue {
  items: AuditEventType[];
}

export type AuditDecision = 'allowed' | 'denied';

/** `GET /api/audit`: the viewer's own activity (users only). */
export interface MyActivityParams {
  days?: number;
  event_type?: string[];
  decision?: AuditDecision;
  page?: number;
  per_page?: number;
}

export interface AuditEvent {
  id: number | string;
  timestamp: string;
  event_type: string;
  operation: string;
  actor_id: string;
  driver_id: string | null;
  actor_type: string | null;
  scope: string;
  /** Null where the viewer may not learn who owns it (a person, for an Admin). */
  owner_id: string | null;
  memory_id: string | null;
  memory_stub: string | null;
  memory_version: number | null;
  decision: 'allowed' | 'denied';
  metadata: Record<string, unknown>;
  change?: {
    before: { version: number; content: string; weight: number };
    after: { version: number; content: string; weight: number };
  };
}

export interface MyReads {
  /** Headline counts for the period; optional on older backends. */
  summary?: { reads_by_others: number; personal_by_others: number; admin_without_workflow: number; incident_grants: number };
  days: number;
  who: 'others' | 'all';
  identities: string[];
  total: number;
  readers: {
    actor_id: string;
    driver_id: string | null;
    count: number;
    last: string;
    kinds: string[];
    denied: number;
    yours: boolean;
    via_dashboard: boolean;
    /** Distinct memories read. */
    memories?: number;
    /** Why the read was allowed: project member, project owner, review workflow, incident… */
    reason?: string | null;
    reason_kind?: 'project' | 'review' | 'incident' | 'own' | null;
  }[];
  top_memories: { id: string; stub: string; scope: string; count: number }[];
  events: {
    id: number | string;
    timestamp: string;
    event_type: string;
    actor_id: string;
    driver_id: string | null;
    decision: string;
    memory_id: string;
    memory_stub: string;
    yours: boolean;
    break_glass: boolean;
  }[];
}

export interface AuditResponse {
  items: AuditEvent[];
  total: number;
  page: number;
  per_page: number;
  event_types: string[];
  operations: Record<string, string>;
  denied_total: number;
  /** Aggregated in Core over the entire filtered selection, before paging. */
  by_actor?: { actor_id: string; count: number; last: string }[];
  other_actor_events?: number;
  /** Denied tab only: user actions vs. permission checks the dashboard made while loading pages. */
  origin_counts?: { user_action: number; dashboard_check: number } | null;
  /** #667: operations on user memories an admin may not see (super-users see all). */
  hidden_user_operations?: number;
  retention_days: number;
}

/**
 * Audit & forensics (#732), shaped like memoryhub-ui/backend/src/admin_audit_adapter.py:
 * only shared scopes the Admin moderates and only what service identities (or the
 * Admin) did. People, their personal memories and their own agents never appear.
 */
export interface AdminAuditEvent {
  id: number;
  timestamp: string;
  event_type: string;
  operation: string;
  actor_id: string;
  driver_id: string;
  scope: string;
  /** Null when the owner is a person. */
  owner_id: string | null;
  memory_id: string | null;
  decision: AuditDecision;
  /** Identifiers and outcomes only; free text is never returned. */
  metadata: Record<string, unknown>;
}

export interface AdminAuditParams {
  days?: number;
  event_type?: string[];
  decision?: AuditDecision;
  actor?: string;
  scope?: string;
  memory_id?: string;
  sort?: 'newest' | 'oldest';
  cursor?: string;
  per_page?: number;
}

export interface AdminAuditResponse {
  items: AdminAuditEvent[];
  next_cursor: string | null;
  /** Up to 10,000; `total_capped` says there are more. */
  total: number;
  total_capped: boolean;
  days: number;
  retention_days: number;
  sort: 'newest' | 'oldest';
  per_page: number;
  /** The scopes this Admin moderates. */
  scopes: string[];
}

export interface ForensicMemory {
  id: string;
  scope: Scope;
  version: number;
  /** Null when the Admin may not see the content. */
  stub: string | null;
  deleted: boolean;
}

export interface ForensicEvent extends AdminAuditEvent {
  memory: ForensicMemory | null;
}

export interface ForensicsResponse {
  actor: string;
  from: string;
  to: string;
  truncated: boolean;
  sessions: { session_id: string | null; at: string }[];
  /** One entry per search call, with the memories it was served in rank order. */
  calls: { query_id: string; at: string; session_id: string | null; served: ForensicEvent[] }[];
  reads: ForensicEvent[];
  events: ForensicEvent[];
}

export interface MemoryUsage {
  days: number;
  full_text?: boolean;
  served: number;
  used: number;
  skipped: number;
  full: number;
  reads?: number;
  last?: string | null;
  use_rate: number | null;
}

export interface UsageSummary extends MemoryUsage {
  memories_served: number;
  /** Tenant-wide use rate split by kind of agent; optional on older backends. */
  by_kind?: { user_agents: number | null; service_agents: number | null } | null;
  skipped_most: { id: string; stub: string; scope: Scope; weight: number; served: number; used: number; skipped: number; use_rate: number | null; redacted?: boolean }[];
}
