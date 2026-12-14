import Clients from '@/pages/Clients';
import type { ScreenDef } from '../types';

export default { path: '/clients', label: 'OAuth clients & keys', title: 'OAuth clients & keys', render: (r) => <Clients route={r} /> } satisfies ScreenDef;
