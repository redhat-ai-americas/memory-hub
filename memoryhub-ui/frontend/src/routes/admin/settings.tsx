import Settings from '@/pages/Settings';
import type { ScreenDef } from '../types';

export default { path: '/settings', label: 'Tenant settings', title: 'Tenant settings', render: () => <Settings /> } satisfies ScreenDef;
