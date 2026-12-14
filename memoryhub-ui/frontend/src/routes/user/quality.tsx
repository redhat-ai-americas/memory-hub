import RetrievalOps from '@/pages/RetrievalOps';
import type { ScreenDef } from '../types';

export default { path: '/quality', label: 'Retrieval checks', title: 'Retrieval checks', render: (route) => <RetrievalOps route={route} /> } satisfies ScreenDef;
