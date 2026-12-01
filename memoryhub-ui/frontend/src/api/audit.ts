import type { AuditCatalogue, AuditResponse, MyActivityParams, MyReads } from '@/types';
import { get, qs } from './http';

/** Audit reads shared by My activity (#718) and Audit & forensics (#732). */
export const auditApi = {
  /** Every event type MemoryHub writes, with labels and domains; the same for every viewer. */
  eventTypes: () => get<AuditCatalogue>('/audit/event-types'),
  /** The viewer's own activity and their agents'; 403 for admins. */
  myActivity: (p: MyActivityParams = {}) => get<AuditResponse>(`/audit${qs({ ...p })}`),
  /** Who read the viewer's memories; 403 for admins. */
  myReads: (days = 30, who: 'others' | 'all' = 'others') => get<MyReads>(`/me/reads${qs({ days, who })}`),
};
