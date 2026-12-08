import Curation from '@/pages/Curation';
import type { ScreenDef } from '../types';

export default { path: '/curation', label: 'Curation rules', title: 'Curation rules', render: (r) => <Curation route={r} /> } satisfies ScreenDef;
