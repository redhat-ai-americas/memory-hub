import type { Role } from '@/types';
import type { ScreenDef } from './types';

export type { ScreenDef } from './types';

type ScreenRole = Extract<Role, 'user' | 'admin'>;

const files = import.meta.glob<{ default: ScreenDef }>(['./user/*.tsx', './admin/*.tsx'], { eager: true });

const byRole: Record<ScreenRole, ScreenDef[]> = { user: [], admin: [] };
for (const [file, module] of Object.entries(files)) {
  byRole[file.startsWith('./admin/') ? 'admin' : 'user'].push(module.default);
}

const screens = (role: Role): ScreenDef[] => (role === 'user' || role === 'admin' ? byRole[role] : []);

/** The screen this role sees at `path`: an exact match first, then a detail prefix. */
export const findScreen = (role: Role, path: string): ScreenDef | undefined =>
  screens(role).find((s) => s.path === path) ?? screens(role).find((s) => s.prefix && path.startsWith(`${s.path}/`));

/** Whether any role has a screen at `path` (for "not available to you" vs "no such page"). */
export const anyScreen = (path: string): boolean => findScreen('user', path) !== undefined || findScreen('admin', path) !== undefined;

export const screenAt = (role: Role, path: string): ScreenDef | undefined => screens(role).find((s) => s.path === path);
