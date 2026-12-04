import Entities from '@/pages/Entities';
import type { ScreenDef } from '../types';

export default { path: '/entities', label: 'Entities', title: 'Entities', render: (r) => <Entities route={r} /> } satisfies ScreenDef;
