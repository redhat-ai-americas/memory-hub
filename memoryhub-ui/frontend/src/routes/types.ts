import type React from 'react';
import type { HashRoute } from '@/hooks/useHashRoute';

/**
 * One screen for one role. A page registers itself by adding a file under
 * `routes/user/` or `routes/admin/` whose default export is a ScreenDef: no
 * shared file changes, so pages can be built in parallel. The menu position
 * comes from `nav.ts`; a menu item appears only when its screen is registered.
 */
export interface ScreenDef {
  /** Hash path, for example '/overview'. */
  path: string;
  /** Also match detail paths under it ('/memory' matches '/memory/<id>'). */
  prefix?: boolean;
  /** The menu item this screen lights up (defaults to `path`). */
  nav?: string;
  /** Menu label for this role. A screen without one is reachable by link only. */
  label?: string;
  /** Browser-tab title for detail pages (menu screens use their label). */
  title: string;
  /** Shown only when the deployment has MemoryHub Labs on (`labs` in /api/me). */
  labs?: boolean;
  /** Count shown beside the menu item. */
  badge?: 'review';
  render: (route: HashRoute) => React.ReactNode;
}
