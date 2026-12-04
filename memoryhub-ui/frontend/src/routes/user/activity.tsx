import MyActivity from '@/pages/MyActivity';
import type { ScreenDef } from '../types';

export default { path: '/audit', label: 'My activity', title: 'My activity', render: (r) => <MyActivity route={r} /> } satisfies ScreenDef;
