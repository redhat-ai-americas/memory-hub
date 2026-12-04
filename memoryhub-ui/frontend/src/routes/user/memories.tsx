import Memories from '@/pages/Memories';
import type { ScreenDef } from '../types';

export default { path: '/memories', label: 'Memory browser', title: 'Memory browser', render: (r) => <Memories route={r} /> } satisfies ScreenDef;
