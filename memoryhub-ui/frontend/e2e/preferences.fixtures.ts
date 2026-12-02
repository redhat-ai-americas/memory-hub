/**
 * Preferences & privacy and the bell (#723) mock, shaped like
 * memoryhub-ui/backend/src/prefs_adapter.py (#763). It keeps state for one page
 * and applies the rules the page depends on: preferences are for users only
 * (403 for admins), PATCH refuses unknown keys and invalid values (422), a
 * changed profile gets the next revision and the previous one goes to history,
 * a named template whose settings change becomes custom, and a save that
 * changes nothing writes nothing. Notifications are per role; marking them read
 * clears what is not newer than `until`.
 */
import { reply, type BffFixture, type Role } from './fixtures';

const CATEGORIES = ['preferences', 'project_decisions', 'procedures', 'facts'];
const EXCLUDES = ['credentials', 'personal_data', 'health', 'customer_data'];
const CHOICES: Record<string, string[]> = {
  confirmation: ['always', 'sensitive', 'never'],
  cadence: ['every_turn', 'session_end', 'explicit'],
  update: ['supersede', 'branch', 'ask'],
};
type Body = Record<string, unknown> & { template: string; include: string[]; exclude: string[]; custom_exclude: string[] };
const TEMPLATES: Record<string, Body> = {
  balanced: { template: 'balanced', include: [...CATEGORIES], exclude: ['credentials'], custom_exclude: [], confirmation: 'sensitive', cadence: 'session_end', update: 'supersede' },
  conservative: {
    template: 'conservative',
    include: ['preferences', 'project_decisions'],
    exclude: [...EXCLUDES],
    custom_exclude: [],
    confirmation: 'always',
    cadence: 'explicit',
    update: 'ask',
  },
  proactive: { template: 'proactive', include: [...CATEGORIES], exclude: ['credentials'], custom_exclude: [], confirmation: 'never', cadence: 'every_turn', update: 'supersede' },
};
const BEHAVIOR_KEYS = ['template', 'include', 'exclude', 'custom_exclude', 'confirmation', 'cadence', 'update'];
const SHAPE: Record<string, string[]> = {
  write: ['default_scope', 'default_weight'],
  dreaming: ['enabled', 'fade_after_days'],
  onboarding: ['dismissed'],
  behavior: BEHAVIOR_KEYS,
};
export const SCHEMA = 'memoryhub.memory-behavior/v1';
const NOW = Date.UTC(2026, 10, 30, 12);
export const minutesAgo = (m: number) => new Date(NOW - m * 60_000).toISOString();

type Notification = { id: string; kind: string; severity: string; event_type: string; title: string; body: string; href: string; at: string };
const NOTIFICATIONS: Record<Role, Notification[]> = {
  user: [
    {
      id: '41',
      kind: 'review',
      severity: 'info',
      event_type: 'request.decided',
      title: 'Your restore request was rejected',
      body: "Open it to see the reviewer's reason.",
      href: '/review?tab=decided&id=a0000000-0000-4000-8000-000000000004',
      at: minutesAgo(5),
    },
    {
      id: '40',
      kind: 'break_glass',
      severity: 'danger',
      event_type: 'admin.quarantine',
      title: 'A memory of yours was quarantined for an incident',
      body: 'Incident reference: INC-42.',
      href: '/memory/11111111-1111-4111-8111-111111111111',
      at: minutesAgo(90),
    },
    {
      id: '39',
      kind: 'contradiction',
      severity: 'warning',
      event_type: 'memory.contradiction_reported',
      title: 'A contradiction was reported on your memory',
      body: 'An observation disagrees with it. Review the report or revise the memory.',
      href: '/memory/11111111-1111-4111-8111-111111111111',
      at: minutesAgo(60 * 30),
    },
  ],
  admin: [
    {
      id: '50',
      kind: 'review',
      severity: 'info',
      event_type: 'request.decided',
      title: 'Your hard delete request was approved',
      body: "Open it to see the reviewer's reason.",
      href: '/review?tab=decided&id=b0000000-0000-4000-8000-000000000004',
      at: minutesAgo(3),
    },
  ],
};

const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

export function createPreferencesMock(role: Role, { saved = false, seenMinutesAgo = 60 }: { saved?: boolean; seenMinutesAgo?: number } = {}) {
  let prefs = {
    write: { default_scope: 'user', default_weight: 0.7 },
    dreaming: { enabled: true, fade_after_days: 30 },
    onboarding: { dismissed: false },
    behavior: clone(TEMPLATES.balanced),
  };
  let revision = saved ? 1 : 0;
  let updatedAt: string | null = saved ? minutesAgo(60 * 24 * 3) : null;
  let isSaved = saved;
  const history: Record<string, unknown>[] = [];
  let seenAt: string | null = minutesAgo(seenMinutesAgo);
  let sharingEnabled = false;
  const invitations: { id: string; memory_id: string; memory_stub: string; recipient: string; created_at: string }[] = [];
  /** Every accepted PATCH body and every `until` sent to mark read, for specs to assert. */
  const log: { patches: unknown[]; reads: (string | null)[]; invitations: string[] } = { patches: [], reads: [], invitations: [] };

  const view = () => ({ schema: SCHEMA, revision, updated_at: updatedAt, ...prefs.behavior });
  const body = () => ({
    prefs: { write: prefs.write, dreaming: prefs.dreaming, onboarding: prefs.onboarding, behavior: view() },
    behavior_history: history,
    saved: isSaved,
    profile: {
      schema: SCHEMA,
      templates: TEMPLATES,
      categories: CATEGORIES,
      excludes: EXCLUDES,
      choices: CHOICES,
      enforced: ['personal_data', 'custom_exclude'],
    },
    account: { username: 'mchen', role: 'user', agents: ['mchen-agent'], projects: ['arm-control'], roles: [], own_memories: 12 },
  });

  const invalid = (patch: Record<string, unknown>): string | null => {
    for (const [section, value] of Object.entries(patch)) {
      if (!SHAPE[section]) return `Unknown setting: ${section}`;
      for (const key of Object.keys(value as object)) if (!SHAPE[section].includes(key)) return `Unknown setting: ${section}.${key}`;
    }
    const w = (patch.write as { default_weight?: number } | undefined)?.default_weight;
    if (w !== undefined && (typeof w !== 'number' || w < 0 || w > 1)) return 'write.default_weight must be a number from 0 to 1';
    const topics = (patch.behavior as { custom_exclude?: string[] } | undefined)?.custom_exclude;
    if (topics && topics.length > 20) return 'Never-store topics must be a list of at most 20';
    const fade = (patch.dreaming as { fade_after_days?: number } | undefined)?.fade_after_days;
    if (fade !== undefined && (!Number.isInteger(fade) || fade < 14 || fade > 365)) return 'dreaming.fade_after_days must be an integer from 14 to 365';
    return null;
  };

  const save = (patch: Record<string, unknown>) => {
    const problem = invalid(patch);
    if (problem) return reply(422, { detail: problem });
    log.patches.push(patch);
    const next = clone(prefs);
    for (const [section, value] of Object.entries(patch)) Object.assign((next as Record<string, object>)[section], value);
    const t = TEMPLATES[next.behavior.template];
    if (t && ['include', 'exclude', 'confirmation', 'cadence', 'update'].some((k) => !same(next.behavior[k], t[k]))) next.behavior.template = 'custom';
    if (same(next, prefs) && isSaved) return body();
    if (!same(next.behavior, prefs.behavior) || !isSaved) {
      if (isSaved) history.unshift(view());
      history.splice(5);
      revision += 1;
      updatedAt = minutesAgo(0);
    }
    prefs = next;
    isSaved = true;
    return body();
  };

  const feed = () => {
    const items = NOTIFICATIONS[role].map((n) => ({ ...n, unread: !seenAt || n.at > seenAt }));
    return { items, unread: items.filter((n) => n.unread).length, seen_at: seenAt };
  };

  const fixture: BffFixture = {
    routes: [
      ['GET', /^\/api\/me\/prefs$/],
      ['PATCH', /^\/api\/me\/prefs$/],
      ['GET', /^\/api\/me\/export$/],
      ['GET', /^\/api\/notifications$/],
      ['POST', /^\/api\/notifications\/read$/],
      ['GET', /^\/api\/me\/promotion-sharing$/],
      ['PATCH', /^\/api\/me\/promotion-sharing$/],
      ['POST', /^\/api\/me\/promotion-invitations$/],
      ['DELETE', /^\/api\/me\/promotion-invitations\/[^/]+$/],
    ],
    respond: (r, method, path, _url, raw) => {
      if (path.startsWith('/api/me/') && r !== 'user') return reply(403, { detail: 'Preferences belong to people who use agents; platform admins have none' });
      if (path === '/api/me/prefs') return method === 'GET' ? body() : save((raw ?? {}) as Record<string, unknown>);
      if (path === '/api/me/promotion-sharing') {
        if (method === 'PATCH') sharingEnabled = Boolean((raw as { enabled?: boolean })?.enabled);
        return method === 'GET' ? { enabled: sharingEnabled, invitations } : { enabled: sharingEnabled };
      }
      if (path === '/api/me/promotion-invitations' && method === 'POST') {
        const input = raw as { memory_id: string; recipient: string };
        if (!sharingEnabled) return reply(403, { detail: 'Enable personal promotion invitations first' });
        const invitation = { id: `invite-${invitations.length + 1}`, memory_id: input.memory_id,
          memory_stub: 'My personal memory', recipient: input.recipient, created_at: minutesAgo(0) };
        invitations.push(invitation);
        log.invitations.push(`invite ${input.memory_id} ${input.recipient}`);
        return reply(201, invitation);
      }
      if (path.startsWith('/api/me/promotion-invitations/') && method === 'DELETE') {
        const id = path.split('/').at(-1);
        const index = invitations.findIndex(invitation => invitation.id === id);
        if (index < 0) return reply(404, { detail: 'Invitation not found' });
        invitations.splice(index, 1);
        log.invitations.push(`revoke ${id}`);
        return { revoked: true };
      }
      if (path === '/api/me/export') return { note: 'JSONL in the real BFF' };
      if (path === '/api/notifications') return feed();
      const until = ((raw ?? {}) as { until?: string }).until ?? null;
      log.reads.push(until);
      const mark = until ?? minutesAgo(0);
      if (!seenAt || mark > seenAt) seenAt = mark;
      const f = feed();
      return { seen_at: f.seen_at, unread: f.unread };
    },
  };
  return { fixture, log };
}

export default function preferencesFixture(role: Role): BffFixture {
  return createPreferencesMock(role).fixture;
}
