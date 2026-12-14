import type { AdminAuditParams, AdminAuditResponse, AuditCatalogue, AuditResponse, ForensicsResponse, MyActivityParams, MyReads } from '@/types';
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

/** Audit & forensics (#732): platform admins only. */
export const adminAuditApi = {
  log: (p: AdminAuditParams = {}) => get<AdminAuditResponse>(`/admin/audit${qs({ ...p })}`),
  /** Service identities an Admin may filter by or investigate. */
  actors: () => get<{ items: { id: string }[] }>('/admin/audit/actors'),
  forensics: (actor: string, from: string, to: string) => get<ForensicsResponse>(`/admin/audit/forensics${qs({ actor, from, to })}`),
};
