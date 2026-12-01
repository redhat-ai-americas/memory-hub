import type { BffFixture, Role } from './fixtures';

export default function curationFixture(role: Role): BffFixture {
  let policy = {
    dreaming_schedule: 'Daily 06:00', age_trigger_days: 90, size_trigger_records: 5000,
    auto_quarantine_score: 0.9, compaction: 'suggest', compaction_preview: true,
    keep_provenance: 'always', org_compaction_approval: true,
  };
  let scan = false;
  return {
    routes: [
      ['GET', /^\/api\/rules\/matches$/], ['POST', /^\/api\/rules\/test$/],
      ['POST', /^\/api\/rules\/scan$/], ['GET', /^\/api\/rules\/scan\/[^/]+$/],
      ['GET', /^\/api\/admin\/settings$/], ['PATCH', /^\/api\/admin\/settings$/],
    ],
    respond: (_role, method, path, _url, body) => {
      if (path === '/api/rules/matches') return role === 'user'
        ? { days: 7, available: true, counts: { pii_scan: 3, torque: 2 } }
        : { days: null, available: scan, counts: scan ? { pii_scan: 4 } : {} };
      if (path === '/api/rules/test') {
        const draft = body as { sample: string; pattern?: string; tier: string;
          scope?: string; threshold?: number; action: string; reference?: string };
        if (draft.tier === 'embedding') {
          if (draft.reference || !draft.scope) return { matched: false, action: draft.action, matches: [] };
          return { matched: true, action: draft.action, matches: [{ name: 'similar_memory' }],
            score: 0.96, threshold: draft.threshold };
        }
        return { matched: Boolean(draft.pattern && draft.sample.includes(draft.pattern)),
          action: draft.action, matches: draft.pattern && draft.sample.includes(draft.pattern)
            ? [{ text: draft.pattern, name: draft.pattern }] : [] };
      }
      if (path === '/api/rules/scan' && method === 'POST') {
        scan = true;
        return { job_id: 'scan-1', status: 'queued' };
      }
      if (path.startsWith('/api/rules/scan/')) {
        return { job_id: 'scan-1', status: 'completed', scanned: 12, rules: 2, counts: { pii_scan: 4 } };
      }
      if (path === '/api/admin/settings') {
        if (method === 'PATCH') policy = { ...policy, ...((body as { curation: typeof policy }).curation) };
        return { values: { curation: policy }, meta: { persisted: method === 'PATCH', updated_at: null, updated_by: null } };
      }
      return {};
    },
  };
}
