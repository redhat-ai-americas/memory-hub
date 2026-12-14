import MyAgents from '@/pages/MyAgents';
import type { ScreenDef } from '../types';

export default { path: '/identities', label: 'My agents & API keys', title: 'My agents & API keys', render: (r) => <MyAgents route={r} /> } satisfies ScreenDef;
