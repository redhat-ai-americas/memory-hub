import Review from '@/pages/Review';
import type { ScreenDef } from '../types';

export default { path: '/review', label: 'Contradictions', badge: 'review', title: 'Contradictions', render: (r) => <Review route={r} /> } satisfies ScreenDef;
