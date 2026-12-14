import Memories from '@/pages/Memories';
import type { ScreenDef } from '../types';

export default { path: '/memories', label: 'Content moderation', title: 'Content moderation', render: (r) => <Memories route={r} /> } satisfies ScreenDef;
