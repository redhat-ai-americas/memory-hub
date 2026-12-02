import type { Scope } from './session';

/** Kinds in the review queue (models.requests.REQUEST_KINDS, #749); contradiction reports are listed beside them. */
export type ReviewKind = 'promotion' | 'shared_knowledge' | 'project_access' | 'restore' | 'hard_delete';
export type ReviewListKind = ReviewKind | 'contradiction';

/** The request's memory as the reviewer may see it; `redacted` hides stub and content (#667). */
export interface ReviewMemory {
  id: string;
  stub: string | null;
  content: string | null;
  scope: Scope;
  scope_id: string | null;
  status: string;
  version: number;
  is_current: boolean;
  deleted: boolean;
  redacted: boolean;
}

/** One request in GET /api/review (review_adapter.py `_item`). */
export interface ReviewRequestItem {
  kind: ReviewKind;
  id: string;
  title: string;
  state: 'open' | 'decided' | 'withdrawn';
  outcome: 'approved' | 'rejected' | null;
  /** Hidden for a personal memory that its owner asked to publish. */
  requested_by: string | null;
  requested_at: string | null;
  /** The requester's reason. */
  reason: string | null;
  memory_id: string | null;
  memory_scope: Scope | null;
  memory_scope_id: string | null;
  target_scope: string | null;
  target_scope_id: string | null;
  project: string | null;
  project_role: string | null;
  assigned_to: string | null;
  assigned_at: string | null;
  decided_by: string | null;
  decided_at: string | null;
  decision_reason: string | null;
  can_decide: boolean;
  memory: ReviewMemory | null;
}

/** An open contradiction report beside the requests; resolved through PATCH /api/contradictions/{id}. */
export interface ReviewContradiction {
  kind: 'contradiction';
  id: string;
  title: string;
  state: 'open';
  requested_by: null;
  requested_at: string;
  reason: string;
  memory_id: string;
  memory_scope: Scope;
  memory_scope_id: string | null;
  confidence: number;
  decide_at: string;
}

export interface ReviewQueueResponse {
  items: ReviewRequestItem[];
  contradictions: ReviewContradiction[];
  total: number;
  page: number;
  per_page: number;
  /** Open items per kind that the viewer may decide, whatever the filters. */
  counts: Record<ReviewListKind, number>;
  assigned_to_me: number;
  quarantine_followups?: number;
  viewer: string;
}

export interface ReviewQueueParams {
  kind?: ReviewListKind[];
  state?: 'open' | 'decided' | 'withdrawn' | 'all';
  assigned?: 'me' | 'unassigned' | 'others';
  project?: string;
  memory_status?: 'quarantined';
  page?: number;
  per_page?: number;
}

export interface ReviewHistoryEntry {
  event_type: string;
  actor_id: string;
  timestamp: string;
  outcome: string | null;
  details: Record<string, unknown>;
}

/** GET /api/review/{id}: opening it is recorded as request.read. */
export interface ReviewRequestDetail extends ReviewRequestItem {
  history: ReviewHistoryEntry[];
}

export interface ReviewDecisionResult {
  id: string;
  state: 'open' | 'decided' | 'withdrawn';
  outcome: 'approved' | 'rejected' | null;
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
