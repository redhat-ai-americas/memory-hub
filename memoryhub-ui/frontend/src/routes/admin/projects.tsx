import AdminProjects from '@/pages/Projects';
import type { ScreenDef } from '../types';

export default { path: '/projects', label: 'Projects', title: 'Projects', render: (r) => <AdminProjects route={r} /> } satisfies ScreenDef;
