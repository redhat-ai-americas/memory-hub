import EntityDetail from '@/pages/EntityDetail';
import type { ScreenDef } from '../types';

export default { path: '/entity', prefix: true, nav: '/entities', title: 'Entity', render: (r) => <EntityDetail route={r} /> } satisfies ScreenDef;
