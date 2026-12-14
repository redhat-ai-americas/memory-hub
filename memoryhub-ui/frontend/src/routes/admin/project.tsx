import { ProjectSettings } from '@/pages/Projects';
import type { ScreenDef } from '../types';

export default { path: '/project', prefix: true, nav: '/projects', title: 'Project', render: (r) => <ProjectSettings route={r} /> } satisfies ScreenDef;
