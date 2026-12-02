import Identities from '@/pages/Identities';
import type { ScreenDef } from '../types';

export default { path: '/identities', label: 'Agents & identities', title: 'Agents & identities', render: (r) => <Identities route={r} /> } satisfies ScreenDef;
