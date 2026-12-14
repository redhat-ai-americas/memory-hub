/** GET /api/contradictions. */
export interface ContradictionReport {
  id: string;
  memory_id: string;
  observed_behavior: string;
  confidence: number;
  reporter: string | null;
  created_at: string;
  resolved: boolean;
  resolved_at: string | null;
  can_resolve: boolean;
}

/** GET /api/contradictions/stats. */
export interface ContradictionStats {
  total: number;
  unresolved: number;
  high_confidence: number;
  medium_confidence: number;
  low_confidence: number;
}
