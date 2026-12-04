import Dreaming from '@/pages/Dreaming';
import type { ScreenDef } from '../types';

export default {
  path: '/hygiene', label: 'Dreaming', title: 'Dreaming', labs: true,
  render: () => <Dreaming />,
} satisfies ScreenDef;
