# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This is a monorepo — each published package has its own section so releases
can be tracked independently. Packages that have not yet cut a tagged release
are tracked under "Unreleased" until they do.

For the full commit history, see `git log` or the
[GitHub commit view](https://github.com/redhat-ai-americas/memory-hub/commits/main).

## memoryhub (SDK)

Published to PyPI as [`memoryhub`](https://pypi.org/project/memoryhub/). Lives in [`sdk/`](sdk/).

### [Unreleased]

- **Actionable MCP errors (#655)**: MCP tool failures include structured
  `error` and `next_action` fields. SDK exceptions expose the recovery hint
  through `next_action`.
- **Procedural graph content type (#552)**: `content_type` accepts `"procedural"` for directed-graph runbooks (procedure root + `procedure_step` children). `create_relationship()` accepts three new topology edge types: `precedes`, `requires`, `alternative_to`. Docstrings for `search()`/`list()`/`write()` corrected from the stale `"declarative"` label to the actual `"knowledge"` value.
- **Localized procedural guidance (#553)**: `search()` accepts `current_step_id` and `max_hops`. When the step id is set, the server skips ranking and `SearchResult.query_ignored` is true. `get_guidance()` calls `memory(action="guidance")`.
- **Fixed (#553)**: `get_injection_block()` rendered a `result_type="guidance"` result as an empty string, silently dropping localized guidance from the SDK's prompt-injection path. It now injects `guidance_text`; the neighborhood that produced it is not injected.

### [0.6.0] — 2026-04-23

- **Stub result compatibility (#205)**: Default `content` and `owner_id` to
  empty strings in `Memory` model. Fixes Pydantic validation failures when
  cache-optimized search returns stub results.

### [0.5.1] — 2026-04-14

- **Edge-case fix**: Normalize empty URL string to `None` to avoid transport
  errors when only `api_key` is provided.

### [0.5.0] — 2026-04-12

- **API key backward-compat shim (#184)**: `api_key` and `server_url`
  constructor arguments accepted alongside the canonical `url` parameter.
- **Cache-optimized assembly (#175)**: `search()` returns results in a
  stable order that maximizes KV cache hit rates when injected into prompts.
- **Tool consolidation (#173, #174)**: `suggest_merge` and
  `get_memory_history` merged into existing tools.

### [0.4.0] — 2026-04-09

- **Campaign & domain parameter support (#164)**: Added `project_id` to all 11
  client methods for campaign enrollment verification. Added `domains` and
  `domain_boost_weight` to `search()`, and `domains` to `write()`/`update()`.
- All parameters are optional — existing callers are unaffected.

### [0.3.0] — 2026-04-09

- Session focus support (#61): `set_session_focus()`, `get_focus_history()`,
  two-vector retrieval via `focus`/`session_focus_weight` on `search()`.
- Push notification support (#62): `on_memory_updated()` for Pattern E.

### [0.2.0] — 2026-04-09

- **Error handling overhaul (#97)**: All MCP tools now raise `ToolError` instead
  of returning error dicts. SDK classifies error messages by prefix into typed
  exceptions: `AuthenticationError`, `CurationVetoError`, `NotFoundError`,
  `PermissionDeniedError`, `ConflictError`, `ValidationError`.

### [0.1.0] — 2026-04-05

- Initial SDK release. Typed async client wrapping the MCP tool catalog,
  OAuth 2.1 token management, `.memoryhub.yaml` auto-discovery for
  project-level retrieval defaults.
- Tag: `sdk/v0.1.0`

### [0.0.1] — 2026-04-05

- Release pipeline bring-up. Added `LICENSE`, published scaffold package.
- Tag: `sdk/v0.0.1`

## memoryhub-cli

Published to PyPI as [`memoryhub-cli`](https://pypi.org/project/memoryhub-cli/). Lives in [`memoryhub-cli/`](memoryhub-cli/).

### [Unreleased]

- **SessionStart diagnostics (#655)**: Generated hooks explain why MemoryHub
  memories could not be loaded and recommend a recovery action while allowing
  the session to start.
- **Procedural content type (#552)**: `--content-type` on `search`, `list`, and `write` now documents `procedural` alongside `experiential`/`knowledge`/`behavioral`. `memoryhub graph relate` lists the three new edge types (`precedes`, `requires`, `alternative_to`) in its help text.
- **Localized procedural guidance (#553)**: `search --current-step-id` requests localized guidance and prints it instead of a ranked table. `memoryhub graph guidance` prints the generated text and hop count.

### [0.3.0] — 2026-04-09

- **Campaign & domain parameter support (#164)**: Added `--project-id` to
  search, read, write, delete, and history commands. Added `--domain` to
  search and write. Auto-loads `project_id` from `.memoryhub.yaml` campaigns.

### [0.2.0] — 2026-04-09

- Campaign enrollment prompt in `memoryhub config init` (#160).
- API key check after config init (#153).

### [0.1.0] — 2026-04-09

- Initial release. Terminal client with search, read, write, delete, and
  history commands.
- `memoryhub config init` for generating `.memoryhub.yaml` and
  `.claude/rules/memoryhub-loading.md`.
- `memoryhub config regenerate` for re-rendering rule files.
- Tag: `memoryhub-cli/v0.1.0`

## memory-hub-mcp

MCP server. Lives in [`memory-hub-mcp/`](memory-hub-mcp/). Deployed to
OpenShift; not published as a package.

### [Unreleased]

- Tenant curation thresholds and contradiction revision thresholds now use the
  effective tenant policy instead of transport-local constants (#734).
- **Actionable tool errors (#655)**: MCP tool failures include structured
  `error` and `next_action` fields, plus readable error text for agents.
- Contradiction resolution now stages its required audit event in the same
  transaction as the mutation, preserves soft-deleted-memory compatibility,
  and emits the compatibility log only after commit (#738).
- Project writes are refused for archived projects and viewer memberships.
  `manage_project` creates projects and adds and removes members through the
  same Core project governance as the dashboard: it accepts the owner, admin,
  member and viewer roles, keeps the last owner and manager, refuses archived
  projects and audits every change with `via: "mcp"` (#720, #728).
- `read_memory` with `include_versions` returns each version's `weight`,
  `actor_id` and `driver_id`, as the dashboard's memory page does (#713).
- `search_memory` runs the shared Core search pipeline; its behavior is
  unchanged (#714).
- **Project membership authorization (#514)**: `list_memory` and `search_memory` verify membership in the resolved tenant before serving an explicit `project_id`, regardless of the project-isolation setting. For requests without an explicit project, when isolation is enabled and membership claims are empty, both tools use tenant-scoped database memberships for retrieval and authorization filters.

- **Procedural graph content type, Phase 1 (#552)**: `write`/`list`/`search` accept `content_type="procedural"`; `relate` accepts `precedes`/`requires`/`alternative_to` edge types (`mentions` remains system-managed). `reconstruct` is unchanged and still scoped to `behavioral` only — procedural graphs are not returned by it. Retrieval/traversal support is #553, not this change.
- **Changed (#553)**: the `search_memory` guidance entry now carries a compact neighborhood (ids, stubs, typed edges; `neighborhood_detail: "compact"`) instead of the full subgraph, which was dozens of times the size of the guidance prose it accompanied. `manage_graph(action="get_guidance")` still returns the full neighborhood, marked `neighborhood_detail: "full"`.
- **Localized procedural guidance (#553)**: `search_memory` accepts optional `current_step_id`. When it is set, ranking is skipped and the response is one `result_type: "guidance"` entry with `query_ignored: true`. When it is absent, search is unchanged, including `content_type="procedural"`. `manage_graph(action="get_guidance")` and `memory(action="guidance")` return the same neighborhood and prose. Signed off 2026-09-21: short-circuit with a loudly ignored query; no auto-localization without `current_step_id`.

- `search_memory` records a `memory.served` audit event for every memory it
  returns (rank, full or stub), and its audit events now persist. Denied
  audit events persist even when the tool's transaction rolls back.
- `write_memory` applies the preferences of the person the agent acts for:
  omitted `scope` and `weight` use their defaults (`user` and 0.7 unless they
  or their tenant set another), and a write about a topic they asked never to store,
  or with personal data when they excluded it, is refused and audited as a
  denied `memory.write`. Parameter checks on `parent_id` and `branch_type`
  now run before the write is audited.

- FastMCP 3 server exposing the 13 MemoryHub tools over streamable-HTTP.

## memoryhub-core (server-side library)

Lives at the repo root in [`src/memoryhub_core/`](src/memoryhub_core/). Consumed by
memory-hub-mcp and memoryhub-auth; not published as a standalone package.

### [Unreleased]

- Requests (`models/requests.py`, `queries/requests.py`, `services/requests.py`,
  migration `034_requests`): submit, withdraw and the locked decided
  transition for promotion, shared-knowledge, project-access and restore
  requests. Decisions require a non-empty reason. Every change is audited
  in its own transaction (#719, #730).
- Review queue (`queries/review_queue.py`, `services/review_queue.py`, migration
  `037_review_queue`): reviewers see only requests they may decide
  (`Access.can_decide_request`), take or hand back a request, and decide it
  in one transaction that applies the change through its owning service.
  Admins never see requests about personal memories (#667). Promotion and
  memory creation accept `commit=False`. Approving project access adds the
  membership through project governance, which rechecks the reviewer's live
  project role, refuses archived projects and audits `project.member_added`;
  people may ask for the admin, member or viewer role, never owner (#730).
- Memory lifecycle (`services/lifecycle.py`): `restore_deleted` undoes exactly
  one soft delete and `hard_delete` removes a memory's whole version and
  descendant closure, both in the caller's transaction with tenant and
  moderation checks and their own audit event. Review decisions on restore
  and hard-delete requests now apply them; personal memories are never
  changed through review (#667). The operator hard delete
  (`services.admin.hard_delete_memory`) uses the same removal, so newer
  versions and deeper descendants are no longer left behind (#712, #729).
- Memory views (`services/memory_views.py`): one browser page, timeline and
  memory page for the dashboard, with row visibility applied in SQL before
  paging, counting and grouping, the same redaction for every row, and one
  `capabilities` set per memory (write, delete, quarantine, unquarantine,
  contradiction report, restore and hard-delete requests, promotion targets).
  Open lifecycle requests are shown without who raised them (#667). An Admin
  can open quarantined and deleted memories in moderated categories; the
  author of a removed memory outside personal scope can open it, without its
  content, to ask for it back. The "contradicted" facet now counts exactly
  what its filter returns (#712, #713).
- Memory moderation (`services/memory_moderation.py`): quarantine, release and
  contradiction reports authorize every memory under lock and stage their
  audit rows in the same transaction (#712, #713).
- Version history entries (`MemoryVersionInfo`, used by MCP `read_memory` with
  `include_versions` and by the dashboard) include each version's `weight`,
  `actor_id` and `driver_id` (#713).
- Curation rule hits are recorded without sample text for allowed and denied
  writes. The Core batch scanner reuses the write pipeline and records an
  aggregate result for shared rules and administrator-moderated memories
  (#722, #731).
- Knowledge documents, context packs, living pages and personal Dreaming runs
  share Core visibility and write services. Scheduled Dreaming uses locked
  database rows; accepted insights keep source provenance (#715, #716).
- Added the shared tenant policy path for retrieval defaults, memory quotas,
  curation controls and audit retention, including tenant-scoped activity
  windows and quota enforcement (#734).
- Centralized human memory, graph, entity, rule and identity queries and policies
  in Core for dashboard adapters and shared services (#738). Read-only deletion
  capabilities and mutation preflight use the same recursive closure.
- Subscriber shutdown honors pending cancellation even when a dependency
  swallows `CancelledError` during a Python 3.11 `wait_for` race (#738).
- Agent owners (`services/identities.py`): Admins assign, change or clear an
  agent's owner and people link an unowned agent, all on the one owner binding
  with row locks and audit events. `queries.identities.identity_activity`
  counts an identity's searches, writes and denials from the audit log, and
  `Access.can_see_identity_activity` shows Admins service identities only
  (#667, #721, #726, #727).
- Revision curation, deletion preflight/staging and batched project queries
  are shared by HTTP and MCP. Deleted descendants retain their original
  timestamps and are excluded from deletion counts (#738).
- Projects have owner, project manager, contributor and viewer roles, a
  memory quota, a declared memory policy and archive state. Archived projects
  and viewer memberships are read-only on human and agent write paths. Teams
  and campaign enrollment are managed through shared Core services that stage
  their audit event in the mutation's transaction (#720, #728).
- Audit read models in `queries/audit.py`: memory access log, agent usage with
  one definition of "used", usage summaries, a person's reads and activity.
  `Access.can_view_access_log` limits the log to authors and project admins.
- Audit & forensics for platform admins (`queries/admin_audit.py`): the
  tenant log limited in SQL, before counting and paging, to scopes the Admin
  moderates and to what service identities (or the Admin) did. People, their
  personal memories and their own agents never appear; owners that are people
  and free-text metadata are redacted. Keyset paging, sorting, a window capped
  by audit retention, and forensics of one service identity by search call and
  session.
- Per-person preferences and tenant defaults (`models/user_prefs.py`,
  `services/user_prefs.py`, migration `040_user_preferences`): write
  defaults, never-store choices, a versioned memory-behavior profile, the
  Dreaming opt-out and onboarding state, read by the dashboard, MCP and
  Dreaming through one function. Changes are audited
  (`settings.preferences_changed`, `settings.tenant_changed`) in the same
  transaction. Dreaming skips the conversations of people who turned it off.
- Notification feed (`queries/notifications.py`) read from audit events: a
  request decision (and, by tenant policy, a reviewer's read), a
  contradiction on the person's memory, an incident action on it, and an
  Admin's change to their agent. No notification rows are written.
- `queries.memories.personal_export`: a person's own personal memories only.
  The JSONL response marks object-store content as truncated until the BFF
  can retrieve the full object.
- One search pipeline (`services/search.py`) for agents and the dashboard:
  retrieval, ranking, counting, domain boost, branch nesting and the token
  budget rule. `search_memories` and `search_memories_with_focus` accept an
  optional ranking trace, and the dashboard can fall back to full-text
  ranking when embeddings are unavailable (#714).
- Saved retrieval checks, privacy-scoped search telemetry and retryable check
  jobs share Core queries and the search pipeline (#733).

- **Fixed (#553)**: `find_related` wrote each neighbor's stub to the opposite end of the edge, so `RelationshipRead.source_stub` and `target_stub` were inverted in the returned paths. Pre-existing; only observable once #553 began returning these edges through the API.
- **Procedural retrieval (#553)**: `find_related` requires `tenant_id` and applies it in SQL on the start node, every edge, and every neighbor. Each result hop carries direction and role. `resolve_procedure_entry` uses `metadata_.procedure.entry_step_id` when it names a live in-tenant step, and otherwise the single step with no incoming `precedes` edge.
- **Procedural guidance (#553)**: `build_localized_subgraph`, `generate_guidance`, and `localized_guidance` turn that neighborhood into prose via the Stage-3 LLM settings (`llm_extraction_url` / `llm_extraction_model` / `llm_extraction_timeout`) and `prompts/procedural_guidance.yaml`. `localized_guidance` is what `search_memory` and `manage_graph` both call. Decisions 5a and 5b were signed off on 2026-09-21: short-circuit when `current_step_id` is set, flat ranked list when it is absent. See [planning/procedural-graph-retrieval.md](planning/procedural-graph-retrieval.md).
- **Procedural graph schema, Phase 1 (#552)**: Added `ContentType.PROCEDURAL` and `RelationshipType.precedes`/`.requires`/`.alternative_to`. `ck_memory_nodes_content_type` recreated via Alembic migration 030 and mirrored on the `MemoryNode` ORM model so SQLite test schemas enforce it too. See [planning/procedural-graphs.md](planning/procedural-graphs.md) for the design (adjacency-list membership + `memory_relationships` topology; no new tables).

- Models, services, storage, and RBAC. See
  [planning/archive/package-layout.md](planning/archive/package-layout.md) for the split between
  `memoryhub-core` (server) and `memoryhub` (SDK on PyPI).

## memoryhub-auth

OAuth 2.1 authorization server. Lives in [`memoryhub-auth/`](memoryhub-auth/).
Not yet published.

### [Unreleased]

- Tenant client policy now controls API-key lifetime and accepted connection
  methods; audit activity is bounded by the tenant retention window (#734).
- OAuth 2.1 authorization server with PKCE, JWT issuance, LibreChat-compatible
  metadata endpoints.
- Tenant client policy now governs credential methods, key lifetimes and
  assignable scopes. Trusted external issuers require pinned public keys and a
  signed proof before token exchange; issuer changes are audited (#727).
- Clients record their last use (token issue and API-key use) and admin
  responses carry the owner binding. Stand-alone API keys per client
  (`api_keys`, migration 003): issue, list, revoke, optional expiry and last
  use; `/admin/verify-api-key` proves which client a key belongs to (#721, #727).
- **RBAC entitlement (#744)**: with `AUTH_ENTITLEMENT_MODE=openshift-rbac`
  the broker admits only people with the dashboard `use` Role, asks
  OpenShift for `user:info user:check-access` only, and re-checks the person
  at every refresh and for every token of an agent they own. Denials refuse
  without revoking; an unreachable API answers `503`. Refresh tokens record
   their `origin` (auth migration 004).
- **Session integrity (#744)**: refresh and personal-agent tokens verify the
  person's OpenShift `uid` and the shared identity registry; identity
  changes revoke. Refresh-token families with reuse detection (RFC 9700)
   and an absolute session age (`AUTH_SESSION_MAX_AGE`, auth migration 005).
  Non-service clients need a verified owner. Admin endpoints end a person's
  sessions and block or re-enable them.

## memoryhub-ui

Dashboard UI (React frontend + FastAPI backend). Lives in
[`memoryhub-ui/`](memoryhub-ui/). Not yet published.

### [Unreleased]

- Bulk moderation now supports audited weight versioning and reports per-item
  delete or weight failures. Redacted memory details omit the source field (#729).
- The memory source endpoint returns recorded document, conversation and
  provenance references through Core memory visibility rules; unavailable
  references remain empty (#713).
- My requests endpoints: `GET/POST /api/me/requests`, `GET /api/me/requests/{id}`
  and `POST /api/me/requests/{id}/withdraw` (users only).
- Review queue endpoints: `GET /api/review`, `GET /api/review/{id}`,
  `POST /api/review/{id}/assign`, `POST /api/review/{id}/decision` and
  `POST /api/memory/{id}/hard-delete-request`. Approval and rejection require
  a non-empty decision reason.
- Memory browser and memory page endpoints read through Core memory views:
  `GET /api/memories/browse` rows carry `lifecycle`, `pending_requests` and
  the full `capabilities` set; new `GET /api/memories/timeline` (day, week or
  month buckets over the browser's filters) and `GET /api/memory/{id}/versions`
  (paged, with weight and writer per version); `GET /api/memory/{id}/context`
  adds `entities`, `total_versions` and lifecycle fields and opens quarantined
  and deleted memories for moderators. Quarantine, release and contradiction
  reports use Core memory moderation (#712, #713).
- The admin identity directory shares the RBAC-backed people projection and
  adds only a last-call timestamp per person; it does not return activity
  events, identifiers or counts (#725, #726).
- **Users and access (#725)**: administrators can view direct dashboard
  grants and verified profiles without per-person activity, manage named
  user grants in OpenShift RBAC, and suspend signed-in profiles. External
  group and operator bindings remain under cluster administration.
- **SSO invitations (#725)**: admins can issue a single-use invitation to a
  named OpenShift user; the dashboard User role is granted only after that
  person signs in and accepts. Recycled usernames and disabled profiles are
  refused before a RoleBinding is created.
- Identity role endpoints list tenant role scopes and grant or revoke direct
  grants for people and OAuth clients through the shared Core service. Roles
  grant access to matching role-scope memories; they do not change dashboard,
  project or OpenShift permissions. Mutations and audit share one transaction
  (#726).
- Connect and verification endpoints return deployment URLs and a person's
  linked agents, check current auth and grants, and keep per-person history in
  the audit log. Agent-host checks are reported as not run (#721).
- Added shared Overview aggregates with memory and audit visibility applied before counting (#711, #724).
- Added Knowledge and Dreaming dashboard routes. The Dreaming scheduler runs
  due personal reviews while the dashboard is closed (#715, #716).
- Curation rule drafts can be tested against sample text through the shared
  Core regex scanners without persisting the sample (#722, #731).
- Rule matches and background scan status are available through the BFF;
  administrators receive shared-scope aggregates without personal rule names
  or personal memory rows (#722, #731).
- Tenant settings now apply API-key lifetime, retrieval, quota, curation and
  audit-retention policy through shared backend adapters (#734).
- Retrieval check and operations APIs expose saved expectations, run history,
  actual search stage timings and privacy-scoped job status (#733).
- Memory detail adds on-demand Access log, Usage, Source and Similar sections.
  Readers remain subject to the server's access policy; provenance shows
  only references actually recorded for the memory (#713).
- Memory detail (#713): every action on the memory page comes from the
  memory's capabilities: contradiction reports, editing, promotion requests
  (to a project or the organization), quarantine and release, delete, and a
  moderator's request to remove it for good. The author of a deleted or
  quarantined memory sees it without its content and asks a moderator to
  restore it. Versions show weight and writer, the newest 100 load with the
  page and older ones on demand (`GET /api/memory/{id}/versions`); linked
  entities, lifecycle state and open requests are shown.
- Content moderation (#729): bulk weight changes use the shared memory operation; failed selections remain selected for review.
- Memory browser (#712): a Timeline view counts the table's tab, search and
  filters per day, week or month (`GET /api/memories/timeline`), and a bar
  narrows the table to its period. Rows show their lifecycle state and open
  restore or hard-delete requests; quarantine, release, delete and the
  moderator's request to remove a memory for good are offered from each
  row's capabilities. Lifecycle state, request badges, capability checks and
  the moderation dialogs live in `components/memory.tsx` for the memory page.
- My curation rules shows seven-day hit counts and tests regex drafts on
  samples. Admin curation runs a background batch scan and edits the live
  tenant Dreaming and compaction policy (#722, #731).
- Knowledge Labs pages now show living memory summaries, source documents,
  context packs and shared published memories through the Core-backed API
  (#715).
- Dreaming Labs now shows personal run history, insight decisions and schedule
  controls. Consolidated summaries are written once through the Core review
  operation, with editable text and source provenance (#716).
- Retrieval checks and operations screens show run comparisons, search health
  and failed jobs with per-run filtering (#733).
- Added Users & access for OpenShift RBAC grants, group visibility, profile suspension, and access policy (#725).
- Added Users & access for OpenShift RBAC grants, group visibility, profile suspension, SSO invitations, and access policy (#725).
- Added Users & access for OpenShift RBAC grants, team visibility, profile suspension, SSO invitations, and sign-up and privacy policy (#725).
- Added client policy and trusted issuer management to OAuth clients & keys (#727).
- Added shared Overview activity trends, category breakdown, agent usage, onboarding and admin component health (#711, #724).
- Identity details show memory role scopes. Admins can assign and revoke
  grants without changing dashboard administrator access (#726).
- The admin Agents & identities screen follows the directory design: it shows
  only identity status, last call, acts-for metadata, role grants and the
  client identifier, without opening personal detail or credential panels.
- Admins can assign and revoke direct memory-role grants for people and agents;
  these grants do not change dashboard or OpenShift permissions (#726).
- Connected the redesigned dashboard to verified User/Admin capabilities,
  preserving personal-data and individual-activity privacy (#710, #738).
- Fixed stale entity merge previews, complete filter reset and whole-chain
  delete capabilities. Added User/Admin browser regression coverage (#738).
- Identity endpoints: `/api/identities` (with status filter), identity detail
  with 24-hour activity, owner assignment, linking an agent by its API key, and
  stand-alone API keys under `/api/clients/{id}/keys`. Client lists show last
  use and status where the viewer may see them; suspending and resuming a
  client is audited. The admin identity directory exposes only status, last
  call and acts-for metadata in addition to the identity's table fields;
  detailed personal activity and credentials remain private (#721, #726, #727).
- HTTP contradiction review now uses the shared Core locked query, keeps the
  live-memory restriction, and reports typed self-review/state conflicts
  consistently (#738).
- Browse errors replace stale results, writer filters use the actual author,
  graph actions follow per-memory capabilities, and graph reset restores
  current versions (#738).
- Deployment helpers use an explicit OpenShift context (default `mcp-rhoai`)
  and verify Route TLS with the ingress CA or `MEMORYHUB_ROUTE_CA_FILE` (#738).
- Dashboard screens register per role (`src/routes/<role>/`) and the menu
  follows the redesign's layout, so pages can be added in parallel. API
  clients and types are split by domain. `MEMORYHUB_UI_LABS` turns on Labs
  screens (off by default). Page mocks live in `e2e/<page>.fixtures.ts` and
  are loaded by `mockBff` on their own, with `reply(status, body)` for errors.
- Projects & teams BFF endpoints: project settings, member roles, archive,
  confirmed delete, join and leave, campaign enrollment, teams and per-project
  stats limited to the caller's own writes (#720, #728).
- Audit endpoints for pages: `/api/memory/{id}/access-log`, `/api/memory/{id}/usage`,
  `/api/usage/summary`, `/api/me/reads`, `/api/audit` (my activity) and
  `/api/audit/event-types`. Opening a memory in the dashboard is recorded as a read.
- Audit event catalogue (`models/audit_events.py`): every event type, what its
  `owner_id` means, its label and domain, and the reading sets (served, read,
  used, owner-visible). Writers and readers use these names; a test fails when
  code writes an event type that is not listed. Admin actions on a person's
  agent (owner change, suspend, resume, key revoked) appear in that person's
  activity.
- Audit & forensics: `GET /api/admin/audit`, `GET /api/admin/audit/actors` and
  `GET /api/admin/audit/forensics`, platform admins only (#732).
- Preferences, tenant settings and notifications: `GET/PATCH /api/me/prefs`,
  `GET /api/me/export` (personal memories, JSONL), `GET /api/notifications`,
  `POST /api/notifications/read` and `GET/PATCH /api/admin/settings` (#723, #734).
- Tenant settings now centralize retrieval defaults, memory quotas, connection
  policy, curation/compaction controls and audit/conversation retention. Core
  memory writes, MCP search, dashboard search and conversation creation read
  the same tenant policy; deployment-owned model and endpoint values remain
  read-only (#734).
- Search playground backend: `POST /api/search` exposes the `search_memory`
  filters, ranking and response options with pagination, per-result ranking
  signals, cut-off explain and the equivalent MCP/SDK call;
  `GET /api/search/health` reports embedding and reranker availability (#714).
- Search playground page on the shared search API: search_memory filters,
  ranking options and response modes, pagination, per-result ranking signals,
  a cut-off funnel and explain, token budget stubs, embedding and reranker
  health, the keyword fallback notice and the equivalent MCP and SDK calls
  from the BFF (#714).
- Projects & teams pages on the project, team and campaign API: owner,
  project manager, contributor and viewer roles, quota and memory policy,
  per-project stats counting only your own writes, archive, unarchive and
  confirmed delete, campaign enrollment, team links, and teams with leads;
  people join and leave open projects and teams (#720, #728).
- My agents and Agents & identities pages on the identities API: status
  (new, active, stale, revoked), last use and 24-hour activity where the viewer
  may see them, owner binding by an Admin, linking an agent by its API key,
  and named API keys that are issued once and revoked one by one. An Admin
  never sees a user agent's activity or any owner's name (#721, #726).
- My requests page on the requests API: a person submits promotions,
  shared-knowledge submissions, project access (Contributor, Viewer, Project
  manager) and restores, follows each request by state and type, opens one by
  link, and withdraws it while it is open. A duplicate open request links to
  the one already open (#719).
- Review queue page on the review API: platform admins take, hand back and
  decide promotions, shared-knowledge submissions, restores and hard deletes,
  with the reviewer's reason sent to the requester; contradiction reports
  move to a tab of the same page. A person who manages a project decides who
  joins it under My requests › To review. Nobody decides their own request,
  and opening a request is recorded as a read (#730).
- Preferences & privacy page and the notification bell on the preferences API:
  people set write defaults, the memory-behavior profile (templates, never-store
  categories and topics, with what MemoryHub applies to their agents marked),
  the Dreaming opt-out, and download their personal memories. The bell shows
  unread notifications for both roles and marks them read up to the newest one
  shown (#723).
- Tenant settings page on the tenant settings API: platform admins edit the
  organization, defaults for people without saved preferences, retrieval
  defaults, governance, moderation, audit retention, quotas and client policy.
  Deployment values (tenant ID, MCP and auth endpoints, models) are locked and
  say so; settings no component reads yet are marked "Not applied yet". A save
  sends only the changed values (#734).
- My activity page on the audit API: people see what they and their agents did
  and what others did on their requests and memories, filtered on the server by
  period, event type from the audit catalogue and decision, with blocked writes
  and the rule that stopped each one, event details, and who read their
  memories. Shared audit filters and event cells live in `components/audit.tsx`
  for Audit & forensics too (#718).
- Audit & forensics page on the admin audit API: platform admins read the
  tenant log as a timeline filtered on the server by period, event type, decision,
  service identity, scope and memory, sorted either way and paged by cursor, open
  an event with every field, list refusals, and reconstruct what a service
  identity was served and read, by session and search call. People, their
  personal memories and their own agents never appear (#732).
- Agent connection guidance uses deployment endpoints and a selected project;
  connection checks show server results and history while identifying host
  checks that still need to run on the agent host (#721).


- BFF walker, dashboard views, memory inspector.
- **OpenShift RBAC roles (#744)**: dashboard User/Admin come from the
  `memoryhub-dashboard-user` / `-admin` Roles instead of username lists,
  verified with the person's forwarded OpenShift token, cached 30 s and
  failing closed. `dashboard-access.sh` grants, revokes, lists, migrates and
  bootstraps; Admins see assignments read-only. Admitted people get a
  durable `user_id` (`human_identities`, core migration 034); username reuse
  is refused. `MEMORYHUB_UI_ROLE_SOURCE=lists` remains as rollback.
