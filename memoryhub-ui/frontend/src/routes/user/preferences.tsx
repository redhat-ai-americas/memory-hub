import Preferences from '@/pages/Preferences';
import type { ScreenDef } from '../types';

export default { path: '/preferences', label: 'Preferences & privacy', title: 'Preferences & privacy', render: () => <Preferences /> } satisfies ScreenDef;
