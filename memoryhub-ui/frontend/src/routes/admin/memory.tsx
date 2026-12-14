import MemoryDetail from '@/pages/MemoryDetail';
import type { ScreenDef } from '../types';

export default { path: '/memory', prefix: true, nav: '/memories', title: 'Memory detail', render: (r) => <MemoryDetail route={r} /> } satisfies ScreenDef;
