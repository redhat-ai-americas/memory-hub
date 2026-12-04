import Curation from '@/pages/Curation';
import type { ScreenDef } from '../types';

export default { path: '/curation', label: 'My curation rules', title: 'My curation rules', render: (r) => <Curation route={r} /> } satisfies ScreenDef;
