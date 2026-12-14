import type { CurationRule, RulePayload } from '@/types';
import { del, enc, get, patch, post } from './http';

/** Curation rules. */
export const curationApi = {
  rules: () => get<CurationRule[]>('/rules'),
  createRule: (payload: RulePayload) => post<CurationRule>('/rules', payload),
  updateRule: (id: string, payload: RulePayload) => patch<CurationRule>(`/rules/${enc(id)}`, payload),
  deleteRule: (id: string) => del<void>(`/rules/${enc(id)}`),
};
