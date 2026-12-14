import type { ContradictionReport, ContradictionStats } from '@/types';
import { enc, get, patch, qs } from './http';

/** Contradictions (admins resolve). */
export const contradictionsApi = {
  contradictions: (params: { resolved?: boolean; min_confidence?: number; max_confidence?: number } = {}) =>
    get<ContradictionReport[]>(`/contradictions${qs(params)}`),
  contradictionStats: () => get<ContradictionStats>('/contradictions/stats'),
  setContradictionResolved: (id: string, resolved: boolean) =>
    patch<ContradictionReport>(`/contradictions/${enc(id)}`, { resolved }),
};
