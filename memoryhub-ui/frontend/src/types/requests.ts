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

export type MyRequestKind = 'promotion' | 'shared_knowledge' | 'project_access' | 'restore' | 'contradiction';

export interface MyRequest {
  id: string;
  kind: MyRequestKind;
  title: string;
  memory_id: string | null;
  /** Scope chain shown as from → to. */
  from_scope?: string | null;
  from_label?: string | null;
  to_scope?: string | null;
  to_label?: string | null;
  project?: string | null;
  project_role?: string | null;
  submitted_at: string;
  submitted_via?: string | null;
  state: 'open' | 'decided' | 'withdrawn';
  waiting_for?: 'review' | 'project_owner' | null;
  queue_position?: number | null;
  sla?: string | null;
  note?: string | null;
  outcome?: 'approved' | 'rejected' | null;
  decided_by?: string | null;
  decided_by_role?: string | null;
  decided_at?: string | null;
  reason?: string | null;
  withdrawn_at?: string | null;
}

export interface MyRequestsResponse {
  items: MyRequest[];
  counts: { open: number; decided: number; withdrawn: number };
}

export interface NewRequestPayload {
  kind: MyRequestKind;
  memory_id?: string;
  target_scope?: string;
  project?: string;
  project_role?: string;
  reason?: string;
}
