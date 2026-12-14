import Search from '@/pages/Search';
import type { ScreenDef } from '../types';

/** Reachable by link from admin screens; not in the admin menu. */
export default { path: '/search', title: 'Search playground', render: (r) => <Search route={r} /> } satisfies ScreenDef;
