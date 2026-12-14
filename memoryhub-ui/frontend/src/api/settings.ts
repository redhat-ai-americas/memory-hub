import type { SettingsResponse, TenantSettingsPatch } from '@/types';
import { get, patch } from './http';

/** Tenant settings (#734), platform admins only. */
export const settingsApi = {
  settings: () => get<SettingsResponse>('/admin/settings'),
  /** Only the values that changed; the response is the whole document again. */
  saveSettings: (change: TenantSettingsPatch) => patch<SettingsResponse>('/admin/settings', change),
};
