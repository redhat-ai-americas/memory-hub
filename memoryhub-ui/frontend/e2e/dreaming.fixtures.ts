import type { BffFixture, Role } from './fixtures';
import { memoryId } from './fixtures';

const runId = '33333333-3333-4333-8333-333333333334';
const themeId = '44444444-4444-4444-8444-444444444445';
const reportId = '55555555-5555-4555-8555-555555555556';
const memory = { id: memoryId, stub: 'Atlas torque setting is 17 Nm', scope: 'project',
  owner_id: 'mchen', weight: 0.8, version: 1, updated_at: '2026-12-01T12:00:00Z' };

export default function dreamingFixture(_role: Role): BffFixture {
  let settings = { schedule: 'off', window: '06:00', auto: { connections: false, fading: false },
    kinds: { duplicates: true, connections: true, fading: true, contradictions: true, themes: true } };
  let last: Record<string, unknown> | null = null;
  return {
    routes: [
      ['GET', /^\/api\/dreams$/], ['POST', /^\/api\/dreams\/run$/],
      ['PUT', /^\/api\/dreams\/settings$/], ['POST', /^\/api\/dreams\/[^/]+\/insights\/[^/]+$/],
    ],
    respond: (_viewer, method, path, _url, body) => {
      if (path === '/api/dreams' && method === 'GET') return { settings, last,
        history: last ? [{ id: runId, started_at: last.started_at, trigger: 'manual', reviewed: 1,
          duration_ms: 5, counts: last.counts, total: 2, accepted: 0, dismissed: 0 }] : [] };
      if (path === '/api/dreams/settings') {
        settings = { ...settings, ...(body as object) };
        return settings;
      }
      if (path === '/api/dreams/run') {
        last = { id: runId, started_at: '2026-12-01T12:00:00Z', duration_ms: 5,
          trigger: 'manual', reviewed: 1, counts: { themes: 1, contradictions: 1 }, insights: [
            { id: themeId, kind: 'themes', title: 'Consolidate Atlas', detail: 'Write a summary',
              memories: [memory], action: { type: 'consolidate', domain: 'Atlas' },
              confidence: null, status: 'proposed', result: null, auto: false },
            { id: reportId, kind: 'contradictions', title: 'Open contradiction', detail: 'Review report',
              memories: [memory], action: { type: 'review', memory_id: memoryId },
              confidence: null, status: 'proposed', result: null, auto: false },
          ] };
        return last;
      }
      if (path.includes('/insights/') && last) {
        const choice = body as { decision: 'accept' | 'dismiss'; content?: string };
        const id = path.split('/').at(-1);
        const insights = last.insights as Record<string, unknown>[];
        const item = insights.find((insight) => insight.id === id);
        if (!item) return {};
        const decided = { ...item, status: choice.decision === 'accept' ? 'accepted' : 'dismissed',
          result: choice.decision === 'accept' ? 'Consolidated memory written' : null };
        last = { ...last, insights: insights.map((insight) => insight.id === id ? decided : insight) };
        return decided;
      }
      return {};
    },
  };
}
