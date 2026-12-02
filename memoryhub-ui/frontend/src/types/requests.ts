import type { AuditEvent } from './audit';
import type { Scope } from './session';

export interface ReviewSummary {
  kind: 'approval' | 'promotion' | 'contradiction' | 'quarantine' | 'hard_delete' | 'history';
  id: string;
  stub: string;
  content: string;
  scope: Scope;
  owner_id: string;
  actor_id: string | null;
  created_at: string;
  updated_at: string;
  metadata: Record<string, unknown>;
  sources?: number;
  reports?: number;
}

export interface ReviewQueue {
  tab: string;
  /** hard_delete: optional, newer servers with the two-person hard-delete workflow. */
  counts: { approvals: number; promotions: number; contradictions: number; quarantine: number; hard_delete?: number };
  items: (ReviewSummary | (AuditEvent & { kind: 'history' }))[];
  also_waiting: ReviewSummary[];
  approvers_required: number;
  viewer: string;
}

export interface ReviewItem {
  kind: string;
  id: string;
  content: string;
  stub: string;
  scope: Scope;
  scope_id: string | null;
  owner_id: string;
  status: string;
  weight: number;
  version: number;
  requested_by: string;
  requested_at: string;
  reason: string | null;
  injection: 'full' | 'stub';
  branches: { id: string; branch_type: string | null; content: string }[];
  sources: { id: string; stub: string; scope: Scope; owner_id: string }[];
  checks: {
    scan_clean: boolean;
    scan_findings: string[];
    similar: { id: string; stub: string; score: number } | null;
    enterprise_this_month: number;
    has_provenance: boolean;
  };
  contradictions: { id: string; observed_behavior: string; confidence: number; reporter: string; created_at: string }[];
  contradiction_threshold: number;
  history: { event_type: string; actor_id: string; timestamp: string; comment: string | null }[];
  reach_agents: number;
  approvers_required: number;
  can_decide: boolean;
}

/** Kinds a person submits (memoryhub_core.services.requests.USER_KINDS, #748). */
export type MyRequestKind = 'promotion' | 'shared_knowledge' | 'project_access' | 'restore';
export type RequestState = 'open' | 'decided' | 'withdrawn';
export type RequestOutcome = 'approved' | 'rejected';

/**
 * One of the viewer's requests, as GET /api/me/requests answers it
 * (memoryhub-ui/backend/src/requests_adapter.py `_view`). Every key is
 * present; a value the server does not know yet is null.
 */
export interface MyRequest {
  id: string;
  kind: MyRequestKind;
  /** The memory's stub, "Join project <name>", or "Memory not available" when it can no longer be read. */
  title: string;
  memory_id: string | null;
  /** Scope chain shown as from → to (for a restore: where it is now → where it returns). */
  from_scope: string | null;
  from_label: string | null;
  to_scope: string | null;
  to_label: string | null;
  project: string | null;
  project_role: string | null;
  submitted_at: string;
  submitted_via: string | null;
  state: RequestState;
  /** Set while open: who decides. */
  waiting_for: 'review' | 'project_owner' | null;
  /** Not reported by the server yet (always null). */
  queue_position: number | null;
  sla: string | null;
  /** The requester's own note (the reason given when submitting). */
  note: string | null;
  outcome: RequestOutcome | null;
  decided_by: string | null;
  /** Not reported by the server yet (always null). */
  decided_by_role: string | null;
  decided_at: string | null;
  /** The reviewer's reason. */
  reason: string | null;
  withdrawn_at: string | null;
}

export interface MyRequestsResponse {
  items: MyRequest[];
  /** Counts by state, independent of the `state` filter. */
  counts: Record<RequestState, number>;
}

/** POST /api/me/requests. Promotion targets: project (with `project`) or organizational. */
export interface NewRequestPayload {
  kind: MyRequestKind;
  memory_id?: string;
  target_scope?: 'project' | 'organizational';
  project?: string;
  /** Project access: member (contributor), viewer or admin (project manager). */
  project_role?: string;
  reason?: string;
}

/** 409 detail when the same ask is already open. */
export interface DuplicateRequestDetail {
  message: string;
  request_id: string | null;
}

/** A private source shared with this person for one project publication proposal. */
export interface ReceivedPromotionInvitation {
  id: string;
  memory_id: string;
  stub: string;
  content: string;
  owner: string;
  created_at: string;
}
