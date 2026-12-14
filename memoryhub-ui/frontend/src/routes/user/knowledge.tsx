import Knowledge from '@/pages/Knowledge';
import type { ScreenDef } from '../types';

export default {
  path: '/knowledge', prefix: true, label: 'Knowledge', title: 'Knowledge', labs: true,
  render: (route) => <Knowledge route={route} />,
} satisfies ScreenDef;
