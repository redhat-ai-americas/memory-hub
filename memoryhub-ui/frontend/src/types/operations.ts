export interface JobRow {
  id: string;
  owner: string;
  kind: string;
  label: string;
  status: 'ok' | 'failed' | 'running';
  trigger: string;
  started_at: string;
  finished_at: string | null;
  duration_ms: number | null;
  attempts: number;
  correlation_id: string;
  retry_of: string | null;
  error: string | null;
  retryable: boolean;
  stale: boolean;
  detail: Record<string, unknown>;
}

export interface OperationsResponse {
  items: JobRow[];
  kinds: { kind: string; label: string; ok: number; failed: number; running: number; avg_ms?: number; p95_ms?: number }[];
  by_day: { date: string; ok: number; failed: number; running: number }[];
  days: number;
  scope: 'own' | 'service_and_own';
}
