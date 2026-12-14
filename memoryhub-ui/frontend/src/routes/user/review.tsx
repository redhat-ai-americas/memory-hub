import MyRequests from '@/pages/MyRequests';
import type { ScreenDef } from '../types';

export default { path: '/review', label: 'My requests', title: 'My requests', render: (r) => <MyRequests route={r} /> } satisfies ScreenDef;
