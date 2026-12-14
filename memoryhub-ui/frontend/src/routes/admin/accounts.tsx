import Accounts from '@/pages/Accounts';
import type { ScreenDef } from '../types';

export default { path: '/accounts', label: 'Users & access', title: 'Users & access', render: () => <Accounts /> } satisfies ScreenDef;
