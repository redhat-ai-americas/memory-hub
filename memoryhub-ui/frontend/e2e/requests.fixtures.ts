/**
 * My requests (#719) mock, shaped like memoryhub-ui/backend/src/requests_adapter.py
 * (#748). It keeps state for one page, so a flow sees its own changes, and it
 * applies the rules the page depends on: users only, promotion targets,
 * duplicate open requests (409 with the open request's id), restore only for a
 * deleted or quarantined memory of one's own, withdraw only while open.
 *
 * The review queue (#730, review_adapter.py from #749) shares the mock: an
 * Admin decides promotions, project access, restores and hard deletes.
 * Nobody decides their own request, and
 * restore and hard-delete decisions answer 501 when the server has no memory
 * lifecycle (#750), which a spec turns on with `{ lifecycle: false }`.
 */
import { memoryId, otherMemoryId, reply, type BffFixture, type Role } from './fixtures';

export const deletedMemoryId = '66666666-6666-4666-8666-666666666666';
export const quarantinedMemoryId = '77777777-7777-4777-8777-777777777777';
export const reviewIds = {
  promotion: 'b0000000-0000-4000-8000-000000000001',
  restore: 'b0000000-0000-4000-8000-000000000002',
  quarantineRestore: 'b0000000-0000-4000-8000-000000000008',
  hardDelete: 'b0000000-0000-4000-8000-000000000003',
  ownHardDelete: 'b0000000-0000-4000-8000-000000000004',
  decided: 'b0000000-0000-4000-8000-000000000005',
  access: 'b0000000-0000-4000-8000-000000000006',
  privatePromotion: 'b0000000-0000-4000-8000-000000000007',
};
export const requestIds = {
  openPromotion: 'a0000000-0000-4000-8000-000000000001',
  openAccess: 'a0000000-0000-4000-8000-000000000002',
  approved: 'a0000000-0000-4000-8000-000000000003',
  rejected: 'a0000000-0000-4000-8000-000000000004',
  withdrawn: 'a0000000-0000-4000-8000-000000000005',
};

type Kind = 'promotion' | 'shared_knowledge' | 'project_access' | 'restore';
type Row = Record<string, unknown> & { id: string; kind: Kind; state: 'open' | 'decided' | 'withdrawn' };

const at = (daysAgo: number) => new Date(Date.UTC(2026, 10, 18, 12) - daysAgo * 86_400_000).toISOString();
const STUBS: Record<string, string> = {
  [memoryId]: 'Gripper torque limit is 11.5 N·m',
  [otherMemoryId]: 'Path planner budget is 40 ms',
  [deletedMemoryId]: 'Old calibration notes',
};
const LABELS: Record<string, string> = { user: 'Personal', project: 'Project', organizational: 'Organizational', deleted: 'Deleted' };
const ROLES = ['member', 'viewer', 'admin'];

const base = (id: string, kind: Kind, extra: Record<string, unknown>): Row => ({
  id,
  kind,
  title: '',
  memory_id: null,
  from_scope: null,
  from_label: null,
  to_scope: null,
  to_label: null,
  project: null,
  project_role: null,
  submitted_at: at(1),
  submitted_via: 'dashboard',
  state: 'open',
  waiting_for: 'review',
  queue_position: null,
  sla: null,
  note: null,
  outcome: null,
  decided_by: null,
  decided_by_role: null,
  decided_at: null,
  reason: null,
  withdrawn_at: null,
  ...extra,
});

const memoryRequest = (id: string, kind: Kind, memory: string, target: string, project: string | null, extra: Record<string, unknown> = {}) =>
  base(id, kind, {
    title: STUBS[memory],
    memory_id: memory,
    from_scope: 'user',
    from_label: 'Personal',
    to_scope: target,
    to_label: target === 'project' ? project : LABELS[target],
    ...extra,
  });

export function createRequestsMock(role: Role, { lifecycle = true, moreReviews = 0, privatePromotion = false,
  quarantineFollowup = false } = {}) {
  const rows: Row[] = [
    memoryRequest(requestIds.openPromotion, 'promotion', memoryId, 'organizational', null, { note: 'Every arm team needs this limit', submitted_at: at(2) }),
    base(requestIds.openAccess, 'project_access', { title: 'Join project orbit-p', project: 'orbit-p', project_role: 'viewer', waiting_for: 'project_owner', to_scope: 'project', to_label: 'orbit-p', submitted_at: at(1) }),
    memoryRequest(requestIds.approved, 'promotion', otherMemoryId, 'project', 'atlas-planner', {
      state: 'decided', waiting_for: null, outcome: 'approved', decided_by: 'dosei', decided_at: at(3), reason: 'Useful for the planner team', submitted_at: at(5),
    }),
    base(requestIds.rejected, 'restore', {
      title: STUBS[deletedMemoryId], memory_id: deletedMemoryId, from_scope: 'deleted', from_label: 'Deleted', to_scope: 'user', to_label: 'Personal',
      state: 'decided', waiting_for: null, outcome: 'rejected', decided_by: 'dosei', decided_at: at(4), reason: 'Superseded by the 2026 calibration', submitted_at: at(6),
    }),
    memoryRequest(requestIds.withdrawn, 'shared_knowledge', memoryId, 'organizational', null, { state: 'withdrawn', waiting_for: null, withdrawn_at: at(7), submitted_at: at(8) }),
  ];
  const log: string[] = [];
  let seq = 10;
  const counts = () => ({
    open: rows.filter((r) => r.state === 'open').length,
    decided: rows.filter((r) => r.state === 'decided').length,
    withdrawn: rows.filter((r) => r.state === 'withdrawn').length,
  });
  const fail = (status: number, detail: unknown) => reply(status, { detail });

  const submit = (raw: Record<string, unknown>) => {
    const kind = raw.kind as Kind;
    const memory = raw.memory_id as string | undefined;
    const target = raw.target_scope as string | undefined;
    const project = raw.project as string | undefined;
    let row: Row;
    if (kind === 'promotion' || kind === 'shared_knowledge') {
      if (!memory) return fail(422, 'Choose the memory to promote');
      if (!STUBS[memory] || memory === deletedMemoryId) return fail(404, `Memory ${memory} not found`);
      if (target !== 'project' && target !== 'organizational') return fail(422, 'The target scope must be one of: project, organizational');
      if (target === 'project' && !project) return fail(422, 'Choose the project to promote to');
      row = memoryRequest('', kind, memory, target, project ?? null);
    } else if (kind === 'project_access') {
      if (!project) return fail(422, 'Choose the project to join');
      if (!ROLES.includes(raw.project_role as string)) return fail(422, 'The role must be one of: admin, member, viewer');
      row = base('', kind, { title: `Join project ${project}`, project, project_role: raw.project_role, waiting_for: 'project_owner', to_scope: 'project', to_label: project });
    } else {
      if (memory !== deletedMemoryId) return memory && STUBS[memory] ? fail(422, 'Only a quarantined or deleted memory can be restored') : fail(404, `Memory ${memory} not found`);
      row = base('', kind, { title: STUBS[memory], memory_id: memory, from_scope: 'deleted', from_label: 'Deleted', to_scope: 'user', to_label: 'Personal' });
    }
    const same = rows.find(
      (r) => r.state === 'open' && r.kind === kind && r.memory_id === row.memory_id && r.project === row.project && r.to_scope === row.to_scope,
    );
    if (same) return fail(409, { message: 'An identical request is already open', request_id: same.id });
    seq += 1;
    row.id = `a0000000-0000-4000-8000-0000000000${seq}`;
    row.note = (raw.reason as string | undefined) ?? null;
    row.submitted_at = at(0);
    rows.push(row);
    log.push(`submit ${kind}${target ? ` ${target}` : ''}${project ? ` ${project}` : ''}${raw.project_role ? ` ${raw.project_role}` : ''}`);
    return reply(201, row);
  };

  // Review queue: what the viewer may decide.
  const viewer = role === 'admin' ? 'dosei' : 'mchen';
  const reviewMemory = (id: string, stub: string, scope: string, scopeId: string | null, extra: Record<string, unknown> = {}) => ({
    id, stub, content: `${stub}. Full text.`, scope, scope_id: scopeId, status: 'active', version: 1, is_current: true, deleted: false, redacted: false, ...extra,
  });
  type Review = Record<string, unknown> & { id: string; kind: string; state: string; requested_by: string | null; history: Record<string, unknown>[] };
  const review = (id: string, kind: string, requestedBy: string | null, extra: Record<string, unknown>): Review => ({
    kind, id, title: '', state: 'open', outcome: null, requested_by: requestedBy, requested_at: at(1), reason: null, memory_id: null,
    memory_scope: null, memory_scope_id: null, target_scope: null, target_scope_id: null, project: null, project_role: null,
    assigned_to: null, assigned_at: null, decided_by: null, decided_at: null, decision_reason: null, can_decide: true, memory: null,
    history: requestedBy ? [{ event_type: 'request.created', actor_id: requestedBy, timestamp: at(1), outcome: null, details: {} }] : [],
    ...extra,
  });
  const reviews: Review[] =
    role === 'admin'
      ? [
          review(reviewIds.promotion, 'promotion', 'mchen', {
            title: 'Gripper torque limit is 11.5 N·m', reason: 'Every arm team needs this limit', memory_id: memoryId, memory_scope: 'project',
            memory_scope_id: 'atlas-planner', target_scope: 'organizational', memory: reviewMemory(memoryId, 'Gripper torque limit is 11.5 N·m', 'project', 'atlas-planner'),
          }),
          review(reviewIds.restore, 'restore', 'jlee', {
            title: 'Old calibration notes', reason: 'Still used by the 2025 arm', memory_id: deletedMemoryId, memory_scope: 'project', memory_scope_id: 'atlas-planner',
            memory: reviewMemory(deletedMemoryId, 'Old calibration notes', 'project', 'atlas-planner', { deleted: true }), requested_at: at(2),
          }),
          review(reviewIds.hardDelete, 'hard_delete', 'ops-lead', {
            title: 'Leaked token in a note', reason: 'Contains a credential', memory_id: otherMemoryId, memory_scope: 'project', memory_scope_id: 'atlas-planner',
            memory: reviewMemory(otherMemoryId, 'Leaked token in a note', 'project', 'atlas-planner'), requested_at: at(3),
          }),
          review(reviewIds.ownHardDelete, 'hard_delete', 'dosei', {
            title: 'Duplicate import', memory_id: otherMemoryId, memory_scope: 'project', memory_scope_id: 'atlas-planner',
            memory: reviewMemory(otherMemoryId, 'Duplicate import', 'project', 'atlas-planner'), requested_at: at(4),
          }),
          review(reviewIds.decided, 'promotion', 'jlee', {
            title: 'Path planner budget is 40 ms', state: 'decided', outcome: 'rejected', decided_by: 'dosei', decided_at: at(5), decision_reason: 'Too team-specific',
            can_decide: false, memory_scope: 'project', memory_scope_id: 'atlas-planner', target_scope: 'organizational',
          }),
        ]
      : [];
  if (role === 'admin' && quarantineFollowup) {
    reviews.push(review(reviewIds.quarantineRestore, 'restore', 'jlee', {
      title: 'Held calibration note', reason: 'The quarantine was reviewed', memory_id: quarantinedMemoryId,
      memory_scope: 'project', memory_scope_id: 'atlas-planner',
      memory: reviewMemory(quarantinedMemoryId, 'Held calibration note', 'project', 'atlas-planner', { status: 'quarantined' }),
      requested_at: at(2),
    }));
  }
  if (role === 'admin' && privatePromotion) {
    reviews.push(review(reviewIds.privatePromotion, 'promotion', null, {
      title: 'Personal memory promotion request', requested_at: null, reason: null,
      memory_id: null, memory_scope: 'user', target_scope: 'project', target_scope_id: 'atlas-planner',
      memory: null,
    }));
  }
  for (let i = 0; i < moreReviews; i += 1) {
    reviews.push(review(`c0000000-0000-4000-8000-${String(i).padStart(12, '0')}`, 'promotion', 'jlee', { title: `Additional request ${i + 1}` }));
  }
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const view = ({ history, ...r }: Review) => r;
  const reviewCounts = () => {
    const open = reviews.filter((r) => r.state === 'open');
    const by = (k: string) => open.filter((r) => r.kind === k).length;
    return { promotion: by('promotion'), shared_knowledge: by('shared_knowledge'), project_access: by('project_access'), restore: by('restore'), hard_delete: by('hard_delete'), contradiction: role === 'admin' ? 1 : 0 };
  };
  const event = (r: Review, type: string, extra: Record<string, unknown> = {}) => r.history.push({ event_type: type, actor_id: viewer, timestamp: at(0), outcome: null, details: {}, ...extra });

  function reviewRespond(method: string, path: string, url: URL, raw: unknown): unknown {
    if (path === '/api/review') {
      const kinds = url.searchParams.getAll('kind');
      const state = url.searchParams.get('state') ?? 'open';
      const assigned = url.searchParams.get('assigned');
      const memoryStatus = url.searchParams.get('memory_status');
      const items = reviews.filter(
        (r) => (!kinds.length || kinds.includes(r.kind)) && (state === 'all' || r.state === state)
          && (assigned !== 'me' || r.assigned_to === viewer)
          && (!memoryStatus || (r.memory as { status?: string } | null)?.status === memoryStatus),
      );
      const page = Math.max(1, Number(url.searchParams.get('page') ?? '1'));
      const perPage = Math.max(1, Number(url.searchParams.get('per_page') ?? '50'));
      return { items: items.slice((page - 1) * perPage, page * perPage).map(view), contradictions: [], total: items.length, page, per_page: perPage, counts: reviewCounts(),
        assigned_to_me: reviews.filter((r) => r.state === 'open' && r.assigned_to === viewer).length,
        quarantine_followups: reviews.filter((r) => r.state === 'open' && r.kind === 'restore'
          && (r.memory as { status?: string } | null)?.status === 'quarantined').length, viewer };
    }
    const m = path.match(/^\/api\/review\/([^/]+)(\/assign|\/decision)?$/);
    const r = m && reviews.find((x) => x.id === decodeURIComponent(m[1]));
    if (!r) return fail(404, 'Request not found');
    if (!m![2]) {
      event(r, 'request.read');
      log.push(`read ${r.id}`);
      return { ...view(r), history: r.memory_scope === 'user' ? [] : r.history };
    }
    if (r.state !== 'open') return fail(409, `Request ${r.id} is ${r.state}`);
    const body = (raw ?? {}) as Record<string, unknown>;
    if (m![2] === '/assign') {
      r.assigned_to = body.take === false ? null : viewer;
      r.assigned_at = body.take === false ? null : at(0);
      event(r, body.take === false ? 'request.unassigned' : 'request.assigned');
      log.push(`${body.take === false ? 'unassign' : 'assign'} ${r.id}`);
      return view(r);
    }
    if (r.requested_by === viewer) return fail(409, 'You cannot decide your own request');
    const comment = typeof body.comment === 'string' ? body.comment.trim() : '';
    if (!comment || comment.length > 2000) return fail(422, 'Give a reason for this decision');
    const approve = body.decision === 'approve';
    if (approve && !lifecycle && (r.kind === 'restore' || r.kind === 'hard_delete')) return fail(501, 'Restore and hard delete decisions need the memory lifecycle');
    Object.assign(r, { state: 'decided', outcome: approve ? 'approved' : 'rejected', decided_by: viewer, decided_at: at(0), decision_reason: comment, can_decide: false });
    event(r, 'request.decided', { outcome: r.outcome });
    log.push(`${approve ? 'approve' : 'reject'} ${r.id} "${comment}"`);
    return { id: r.id, state: r.state, outcome: r.outcome };
  }

  function respond(method: string, path: string, url: URL, raw: unknown): unknown {
    if (path.startsWith('/api/review')) return reviewRespond(method, path, url, raw);
    if (role !== 'user') return fail(403, 'Requests are submitted by users');
    if (path === '/api/me/requests' && method === 'GET') {
      const state = url.searchParams.get('state');
      return { items: rows.filter((r) => !state || r.state === state), counts: counts() };
    }
    if (path === '/api/me/requests' && method === 'POST') return submit((raw ?? {}) as Record<string, unknown>);
    const m = path.match(/^\/api\/me\/requests\/([^/]+)(\/withdraw)?$/);
    const row = m && rows.find((r) => r.id === decodeURIComponent(m[1]));
    if (!row) return fail(404, 'Request not found');
    if (!m![2]) return row;
    if (row.state !== 'open') return fail(409, `Request ${row.id} is ${row.state}`);
    row.state = 'withdrawn';
    row.waiting_for = null;
    row.withdrawn_at = at(0);
    log.push(`withdraw ${row.id}`);
    return row;
  }

  return { respond, log };
}

/** Every My requests and review-queue route of the BFF; a fresh stateful mock per page. */
export default function requestsFixture(role: Role, options: { lifecycle?: boolean; moreReviews?: number; privatePromotion?: boolean;
  quarantineFollowup?: boolean } = {}): BffFixture & { log: readonly string[] } {
  const mock = createRequestsMock(role, options);
  return {
    routes: [
      ['GET', /^\/api\/me\/requests$/],
      ['POST', /^\/api\/me\/requests$/],
      ['GET', /^\/api\/me\/requests\/[^/]+$/],
      ['POST', /^\/api\/me\/requests\/[^/]+\/withdraw$/],
      ['GET', /^\/api\/review$/],
      ['GET', /^\/api\/review\/[^/]+$/],
      ['POST', /^\/api\/review\/[^/]+\/(assign|decision)$/],
    ],
    log: mock.log,
    respond: (_role, method, path, url, body) => mock.respond(method, path, url, body),
  };
}
