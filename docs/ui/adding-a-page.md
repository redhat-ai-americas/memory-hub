# Adding a dashboard page

Dashboard pages are built in parallel, one PR per page. The layout below lets a
page PR add files instead of editing shared ones, so two page PRs rarely
conflict. The page design comes from the redesign on the `memoryhub-ui`
branch.

## Backend first

A page uses data through the shared Core layer (see
[query-boundary.md](query-boundary.md)):

- queries in `src/memoryhub_core/queries/<domain>.py`;
- visibility and mutation rules in `memoryhub_core.authorization.human`;
- models for new tables in `src/memoryhub_core/models/`, with one Alembic
  revision chained on the current head;
- thin BFF routes in `memoryhub-ui/backend/src/<domain>_adapter.py`, with no
  SQL. `tests/test_query_boundary.py` enforces this.

Data that more than one page uses (audit, requests, preferences, agents,
projects and teams, search, delete and restore, Labs) has its own capability
PR that lands before the pages that use it.

## Frontend files a page owns

| What | Where |
| --- | --- |
| Screen registration, per role | `src/routes/user/<screen>.tsx`, `src/routes/admin/<screen>.tsx` |
| Page component | `src/pages/<Page>.tsx` (or a folder for a large page) |
| API client for a domain | `src/api/<domain>.ts`, exporting `<domain>Api` built on the `get`/`post`/`patch`/`put`/`del` helpers of `src/api/http.ts`; pages import it directly |
| Response types for a new domain | `src/types/<domain>.ts`, plus one `export type *` line in `src/types/index.ts` |
| e2e mocks | `e2e/<page>.fixtures.ts`, default-exporting `(role) => BffFixture`; `mockBff` loads it on its own |
| e2e scenarios | `e2e/<page>.spec.ts` |

A screen registration is a default-exported `ScreenDef` (`src/routes/types.ts`):

```tsx
import MyRequests from '@/pages/MyRequests';
import type { ScreenDef } from '../types';

export default { path: '/review', label: 'My requests', title: 'My requests', render: (r) => <MyRequests route={r} /> } satisfies ScreenDef;
```

- `src/routes/index.ts` picks up every file under `routes/user/` and
  `routes/admin/` with `import.meta.glob`. Nothing else is edited.
- The menu position comes from `src/nav.ts`, which holds the redesign's full
  layout. A menu item appears only once its screen is registered for that
  role. A screen without a `label` is reachable by link only.
- A screen that the user and the Admin see differently is two files with the
  same `path`. Each role gets its own page, and the two PRs do not conflict.
- `labs: true` hides a screen unless `MEMORYHUB_UI_LABS` is on (`labs` in
  `/api/me`).
- A detail page sets `prefix: true` (it matches `/path/<id>`) and `nav` (the
  menu item it lights up).

## Shared pieces

- Components used by more than one page live in `src/components/`
  (`ui.tsx`, `charts.tsx`, `PeoplePicker.tsx`). A second page imports them and
  never copies them. A new shared component goes in through its own small PR,
  or the first page PR that needs it.
- Styles: tokens and classes in `src/styles/app.css` only.
- `src/api/client.ts` keeps the domains that existed before this layout. New
  domains do not extend it. When a page extends an existing domain file
  (`api/identities.ts`, `api/projects.ts`), its method names say what they act
  on (`apiKeys`, `issueApiKey`, not `list`, `create`), so the combined `api`
  object never has two meanings for one name.
- e2e mocks: a page's `e2e/<page>.fixtures.ts` owns its routes, so the smoke
  spec and other pages' specs see them without importing anything. A stateful
  mock returns `reply(status, body)` for an error. A spec that asserts on the
  mock's state creates the fixture itself and passes it to `mockBff(page,
  role, tweak, [fixture])`, which then takes precedence over the auto-loaded
  copy. `e2e/fixtures.ts` keeps only the routes no page owns yet; a page that
  takes over a domain removes that domain's canned answers from it.

## Checklist

- No new SQL in `memoryhub-ui/backend/src`. Existing `queries/` functions were
  searched before writing a new one.
- Tests that personal data stays hidden from Admins, and that another
  person's data is absent, for every new endpoint.
- Every state change is audited, and two-step changes run in one transaction.
- `alembic heads` shows one head.
- A `CHANGELOG.md` line under `memoryhub-ui`.
