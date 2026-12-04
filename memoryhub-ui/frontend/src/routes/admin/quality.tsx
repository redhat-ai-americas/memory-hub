import RetrievalOps from '@/pages/RetrievalOps';
import type { ScreenDef } from '../types';

export default { path: '/quality', label: 'Retrieval health & operations', title: 'Retrieval health & operations', render: (route) => <RetrievalOps route={route} /> } satisfies ScreenDef;
