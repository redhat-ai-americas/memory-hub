import type { MyPrefsResponse, NotificationsRead, NotificationsResponse, PrefsPatch } from '@/types';
import type { PromotionInvitation, PromotionSharing } from '@/types/preferences';
import { BASE, del, enc, get, patch, post, qs } from './http';

/** Preferences & privacy and the notification bell (#723). */
export const preferencesApi = {
  myPrefs: () => get<MyPrefsResponse>('/me/prefs'),
  /** A partial change; the response is the whole document again. */
  saveMyPrefs: (change: PrefsPatch) => patch<MyPrefsResponse>('/me/prefs', change),
  /** Personal memories only, as JSONL; a plain link so the browser downloads it. */
  exportMineUrl: () => `${BASE}/me/export`,
  notifications: (limit = 20) => get<NotificationsResponse>(`/notifications${qs({ limit })}`),
  /** Marks the feed read up to `until` (the newest item the person saw), or up to now. */
  markNotificationsRead: (until?: string) => post<NotificationsRead>('/notifications/read', until ? { until } : {}),
  promotionSharing: () => get<PromotionSharing>('/me/promotion-sharing'),
  setPromotionSharing: (enabled: boolean) => patch<{ enabled: boolean }>('/me/promotion-sharing', { enabled }),
  inviteToPropose: (memory_id: string, recipient: string) =>
    post<PromotionInvitation>('/me/promotion-invitations', { memory_id, recipient }),
  revokePromotionInvitation: (id: string) => del<{ revoked: boolean }>(`/me/promotion-invitations/${enc(id)}`),
};
