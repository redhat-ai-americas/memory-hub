export interface ConnectInfo {
  mcp_url: string;
  auth_url: string;
  tenant: string;
  agents: string[];
  projects: string[];
  formats: { value: string; label: string; host_checks_available: boolean }[];
}

export type CheckStatus = 'pass' | 'warn' | 'fail' | 'not_run';

export interface ConnectionCheck {
  id: string;
  title: string;
  status: CheckStatus;
  explanation: string;
  next_action: string | null;
  source: 'dashboard';
}

export interface VerificationResult {
  id: string;
  created_at: string;
  source: 'dashboard';
  checks: ConnectionCheck[];
  summary: { pass: number; warn: number; fail: number; not_run: number; state: 'pass' | 'warn' | 'fail' | 'partial' };
}

export interface VerificationHistory {
  schema: string;
  checks: { id: string; title: string }[];
  results: VerificationResult[];
}
