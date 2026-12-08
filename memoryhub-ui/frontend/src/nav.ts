import { screenAt } from '@/routes';
import type { Role } from '@/types';

/**
 * The menu layout from the redesign (memoryhub-ui branch): groups and the order
 * of items for each role. An item shows only when a screen is registered for
 * that role at that path (`routes/<role>/*.tsx`), and a Labs screen only when
 * Labs is on. Labels and badges come from the screen itself.
 */
const LAYOUT: Record<'user' | 'admin', { group?: string; paths: string[] }[]> = {
  user: [
    { paths: ['/overview'] },
    { group: 'My memory', paths: ['/memories', '/search', '/knowledge', '/hygiene', '/entities'] },
    { group: 'Work', paths: ['/audit', '/review', '/projects', '/quality'] },
    { group: 'Agents', paths: ['/identities', '/curation'] },
    { group: 'Account', paths: ['/preferences'] },
  ],
  admin: [
    { paths: ['/overview'] },
    { group: 'People & access', paths: ['/accounts', '/identities', '/clients'] },
    { group: 'Work', paths: ['/projects'] },
    { group: 'Governance', paths: ['/memories', '/review', '/curation', '/incident'] },
    { group: 'Insight', paths: ['/audit', '/quality'] },
    { group: 'Tenant', paths: ['/settings'] },
  ],
};

/** Old screens that now live as a view inside another screen, per role. */
const MOVED: Record<'user' | 'admin', Record<string, { path: string; view: string }>> = {
  user: {
    '/clients': { path: '/identities', view: 'keys' },
    '/connect': { path: '/identities', view: 'connect' },
    '/verify': { path: '/identities', view: 'verify' },
    '/reads': { path: '/audit', view: 'reads' },
    '/operations': { path: '/audit', view: 'jobs' },
    '/quality': { path: '/audit', view: 'checks' },
  },
  admin: {
    '/operations': { path: '/quality', view: 'jobs' },
  },
};

export interface MenuItem {
  path: string;
  label: string;
  badge?: 'review';
}
export interface MenuSection {
  group?: string;
  items: MenuItem[];
}

export const menuFor = (role: Role, labs = false): MenuSection[] => {
  if (role !== 'user' && role !== 'admin') return [];
  return LAYOUT[role]
    .map((section) => ({
      group: section.group,
      items: section.paths.flatMap((path) => {
        const screen = screenAt(role, path);
        if (!screen?.label || (screen.labs && !labs)) return [];
        return [{ path, label: screen.label, badge: screen.badge }];
      }),
    }))
    .filter((section) => section.items.length > 0);
};

/** Where an old path lives now for this role, once its new home is registered. */
export const movedFor = (role: Role, path: string) => {
  if (role !== 'user' && role !== 'admin') return undefined;
  const moved = MOVED[role][path];
  return moved && !screenAt(role, path) && screenAt(role, moved.path) ? moved : undefined;
};
