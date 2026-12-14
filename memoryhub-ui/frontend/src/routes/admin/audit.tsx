import AuditForensics from '@/pages/AuditForensics';
import type { ScreenDef } from '../types';

export default { path: '/audit', label: 'Audit & forensics', title: 'Audit & forensics', render: (r) => <AuditForensics route={r} /> } satisfies ScreenDef;
