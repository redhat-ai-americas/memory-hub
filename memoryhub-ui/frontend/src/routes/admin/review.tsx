import Review from '@/pages/Review';
import type { ScreenDef } from '../types';

export default { path: '/review', label: 'Review queue', badge: 'review', title: 'Review queue', render: (r) => <Review route={r} /> } satisfies ScreenDef;
