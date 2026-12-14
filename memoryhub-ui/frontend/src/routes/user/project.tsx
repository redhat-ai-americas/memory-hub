import { Redirect } from '@/components/Redirect';
import type { ScreenDef } from '../types';

/** Project settings are for admins; users land on the read-only view of the same project. */
export default {
  path: '/project',
  prefix: true,
  nav: '/projects',
  title: 'Project',
  render: (r) => <Redirect to="/projects" params={{ project: decodeURIComponent(r.path.slice('/project/'.length)) }} />,
} satisfies ScreenDef;
