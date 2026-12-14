import MyProjects from '@/pages/MyProjects';
import type { ScreenDef } from '../types';

export default { path: '/projects', label: 'Projects', title: 'Projects', render: (r) => <MyProjects route={r} /> } satisfies ScreenDef;
