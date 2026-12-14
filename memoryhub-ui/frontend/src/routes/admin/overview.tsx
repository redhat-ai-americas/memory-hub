import Overview from '@/pages/Overview';
import type { ScreenDef } from '../types';

export default { path: '/overview', label: 'Tenant overview', title: 'Tenant overview', render: () => <Overview /> } satisfies ScreenDef;
