import type { CurationPolicy, CurationRule, RulePayload, RuleTestResult, SettingsResponse } from '@/types';
import { del, enc, get, patch, post } from './http';

/** Curation rules. */
export const curationApi = {
  rules: () => get<CurationRule[]>('/rules'),
  createRule: (payload: RulePayload) => post<CurationRule>('/rules', payload),
  updateRule: (id: string, payload: RulePayload) => patch<CurationRule>(`/rules/${enc(id)}`, payload),
  deleteRule: (id: string) => del<void>(`/rules/${enc(id)}`),
  testRule: (sample: { tier: string; sample: string; pattern?: string; pattern_set?: string;
    reference?: string; threshold?: number; action: string }) => post<RuleTestResult>('/rules/test', sample),
  ruleMatches: () => get<{ days: number | null; available: boolean; counts: Record<string, number>; scanned?: number; skipped?: number }>('/rules/matches'),
  policy: () => get<SettingsResponse>('/admin/settings'),
  savePolicy: (curation: CurationPolicy) => patch<SettingsResponse>('/admin/settings', { curation }),
  batchScan: async () => {
    const queued = await post<{ job_id: string; status: string }>('/rules/scan');
    for (let attempt = 0; attempt < 120; attempt += 1) {
      const result = await get<{ status: string; scanned?: number; rules?: number;
        matches?: Record<string, number>; counts?: Record<string, number> }>(`/rules/scan/${enc(queued.job_id)}`);
      if (result.status === 'completed') return {
        scanned: result.scanned ?? 0, rules: result.rules ?? 0, matches: result.counts ?? result.matches ?? {},
      };
      if (result.status === 'failed') throw new Error('The batch scan failed.');
      await new Promise((resolve) => window.setTimeout(resolve, 1000));
    }
    throw new Error('The batch scan is still running. Refresh to see the latest counts.');
  },
};
