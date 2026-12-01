import type { BffFixture, Role } from './fixtures';
import { memoryId } from './fixtures';

const now = '2026-12-01T12:00:00Z';
const docId = '11111111-1111-4111-8111-111111111112';
const packId = '22222222-2222-4222-8222-222222222223';
const fact = { text: 'Atlas torque setting is 17 Nm', memory_id: memoryId, memory_ids: [memoryId],
  similar: 0, scope: 'project', weight: 0.8, updated_at: now, stale: false, contradicted: 0 };

export default function knowledgeFixture(_role: Role): BffFixture {
  let document: Record<string, unknown> | null = null;
  let pack: Record<string, unknown> | null = null;
  return {
    routes: [
      ['GET', /^\/api\/knowledge$/], ['GET', /^\/api\/knowledge\/shared$/],
      ['GET', /^\/api\/knowledge\/(me|project)\/[^/]+$/],
      ['GET', /^\/api\/documents$/], ['POST', /^\/api\/documents$/],
      ['GET', /^\/api\/documents\/[^/]+$/], ['PUT', /^\/api\/documents\/[^/]+$/],
      ['DELETE', /^\/api\/documents\/[^/]+$/], ['POST', /^\/api\/documents\/[^/]+\/memories$/],
      ['GET', /^\/api\/context-packs$/], ['POST', /^\/api\/context-packs$/],
      ['GET', /^\/api\/context-packs\/[^/]+$/], ['PATCH', /^\/api\/context-packs\/[^/]+$/],
      ['DELETE', /^\/api\/context-packs\/[^/]+$/], ['GET', /^\/api\/context-packs\/[^/]+\/markdown$/],
      ['GET', /^\/api\/me\/prefs$/],
    ],
    respond: (_viewer, method, path, _url, body) => {
      if (path === '/api/knowledge') return { items: [
        { kind: 'me', id: 'me', title: 'You', source_count: 0, generated_at: now,
          fresh: true, summary: null, sections: [] },
        { kind: 'project', id: 'atlas-planner', title: 'atlas-planner', source_count: 1,
          generated_at: now, fresh: true, summary: { facts: 1, entities: 0, open_questions: 0 }, sections: ['Robotics'] },
      ] };
      if (path.startsWith('/api/knowledge/project/')) return {
        subject: { kind: 'project', id: 'atlas-planner', title: 'atlas-planner' },
        generated_at: now, rebuilt: true, truncated: false, source_count: 1,
        last_source_change: now, summary: { facts: 1, folded: 0, sections: 1, entities: 0, open_questions: 0, stale: 0 },
        highlights: [fact], sections: [{ title: 'Robotics', facts: [fact] }], entities: [], recent: [],
        questions: [], stale: [], changes: null, scopes: { project: 1 },
      };
      if (path.startsWith('/api/knowledge/me/')) return {
        subject: { kind: 'me', id: 'me', title: 'You' }, generated_at: now, rebuilt: true,
        truncated: false, source_count: 0, last_source_change: null,
        summary: { facts: 0, folded: 0, sections: 0, entities: 0, open_questions: 0, stale: 0 },
        highlights: [], sections: [], entities: [], recent: [], questions: [], stale: [], changes: null, scopes: {},
      };
      if (path === '/api/knowledge/shared') return { total: 1, items: [{
        id: memoryId, memory_id: memoryId, title: 'Atlas torque setting', scope: 'project',
        scope_id: 'atlas-planner', source: 'agent', version: 1, audience: 'Atlas members', updated_at: now,
      }] };
      if (path === '/api/me/prefs') return { prefs: { write: { default_scope: 'user', default_weight: 0.7 } } };
      if (path === '/api/documents' && method === 'GET') return { items: document ? [document] : [] };
      if (path === '/api/documents' && method === 'POST') {
        const fields = body as { title: string; body: string; mime: string; project: string | null };
        document = { ...fields, id: docId, owner: 'mchen', version: 1, size: fields.body.length,
          created_at: now, updated_at: now, memories: 0, changed: 0, mine: true,
          passages: [{ i: 0, start: 0, end: fields.body.length, text: fields.body, memories: [] }], links: [] };
        return { id: docId };
      }
      if (path.startsWith('/api/documents/')) {
        if (method === 'DELETE') { document = null; return null; }
        if (method === 'PUT' && document) {
          document = { ...document, ...(body as object), version: Number(document.version) + 1 };
          return { reprocessed: { ok: 0, moved: 0, changed: 0 } };
        }
        if (method === 'POST' && path.endsWith('/memories')) return { created: [memoryId], failed: [] };
        return document;
      }
      if (path === '/api/context-packs' && method === 'GET') return { items: pack ? [pack] : [] };
      if (path === '/api/context-packs' && method === 'POST') {
        const fields = body as { name: string };
        pack = { id: packId, owner: 'mchen', name: fields.name, description: null, pinned: [],
          queries: [], token_budget: 4000, visibility: 'private', project: null, read_only: false,
          agents: [], created_at: now, updated_at: now, last_render: null, mine: true, can_edit: true };
        return { id: packId };
      }
      if (path.startsWith('/api/context-packs/')) {
        if (method === 'DELETE') { pack = null; return null; }
        if (method === 'PATCH' && pack) {
          pack = { ...pack, ...(body as object) };
          return { ok: true };
        }
        if (path.endsWith('/markdown')) return '- Atlas torque setting is 17 Nm';
        return { ...pack, render: { items: [], tokens: 0, budget: pack?.token_budget ?? 4000,
          over_budget: [], hidden: 0, missing: 0, markdown: '', rendered_at: now, as: 'mchen' },
          my_agents: ['claude-code-mchen'] };
      }
      return {};
    },
  };
}
