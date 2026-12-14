export interface BreakGlassGrant {
  id: string;
  username: string;
  incident_ref: string;
  justification: string;
  created_at: string;
  expires_at: string;
  ended_at: string | null;
  active: boolean;
  reads?: number;
  owners?: number;
}

export interface BreakGlassState {
  policy: { enabled: boolean; hours: number; pattern: string; notify_owner: boolean };
  active: BreakGlassGrant | null;
  grants: BreakGlassGrant[];
}

export interface BreakGlassReport {
  month: string;
  grants: BreakGlassGrant[];
  accesses: { actor: string; incident_ref: string | null; owner: string; reads: number; first: string; last: string }[];
  totals: { grants: number; reads: number; owners: number };
}
