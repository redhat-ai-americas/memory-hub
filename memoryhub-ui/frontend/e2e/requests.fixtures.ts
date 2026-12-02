/**
 * My requests (#719) mock, shaped like memoryhub-ui/backend/src/requests_adapter.py
 * (#748). It keeps state for one page, so a flow sees its own changes, and it
 * applies the rules the page depends on: users only, promotion targets,
 * duplicate open requests (409 with the open request's id), restore only for a
 * deleted or quarantined memory of one's own, withdraw only while open.
 */
import { memoryId, otherMemoryId, reply, type BffFixture, type Role } from './fixtures';

export const deletedMemoryId = '66666666-6666-4666-8666-666666666666';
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

export function createRequestsMock(role: Role, invited = false) {
  const received = invited ? [{ id: 'invite-1', memory_id: otherMemoryId,
    stub: STUBS[otherMemoryId], content: 'Private planner budget details', owner: 'jlee', created_at: at(0) }] : [];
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

  function respond(method: string, path: string, url: URL, raw: unknown): unknown {
    if (role !== 'user') return fail(403, 'Requests are submitted by users');
    if (path === '/api/me/promotion-invitations/received') return { items: received };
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

/** Every My requests route of the BFF; a fresh stateful mock per page. */
export default function requestsFixture(role: Role, invited = false): BffFixture & { log: readonly string[] } {
  const mock = createRequestsMock(role, invited);
  return {
    routes: [
      ['GET', /^\/api\/me\/requests$/],
      ['POST', /^\/api\/me\/requests$/],
      ['GET', /^\/api\/me\/requests\/[^/]+$/],
      ['POST', /^\/api\/me\/requests\/[^/]+\/withdraw$/],
      ['GET', /^\/api\/me\/promotion-invitations\/received$/],
    ],
    log: mock.log,
    respond: (_role, method, path, url, body) => mock.respond(method, path, url, body),
  };
}
