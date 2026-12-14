import Search from '@/pages/Search';
import type { ScreenDef } from '../types';

export default { path: '/search', label: 'Search playground', title: 'Search playground', render: (r) => <Search route={r} /> } satisfies ScreenDef;
