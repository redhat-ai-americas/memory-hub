# Retrieval checks and operations

## Ownership

Core owns saved retrieval checks, their run history, search telemetry and job records. The dashboard and MCP transports build an authorized principal and call Core. They do not build their own SQL filters or ranking rules. A check run invokes the same `run_search` pipeline as `search_memory`; it never reimplements ranking.

## Stored data and privacy

- A saved check has a tenant, creator, visibility (`private` or `project`), optional project, validated search request and expected memory IDs. Project checks are readable only with a live project membership. The creator alone may edit or delete a check.
- A check run stores IDs, ranking metrics, stages and cut counts. It does not persist memory text or free-form search errors. The API rechecks current visibility before returning historical IDs or check definitions.
- Search telemetry stores numeric stage times, retrieval mode, reranker status and funnel counts. It never stores query text, returned IDs or memory content.
- A job record stores a kind, status, owner, trigger, correlation ID, timings, attempt count and a bounded error code. The retrieval-check runner is the first producer. Failed check jobs may be retried by their owner.
- A person sees their own checks and project checks through live membership, plus their own runs, telemetry and jobs. An administrator sees only their own checks and runs; operational aggregates include the administrator's own and unbound service records. SQL excludes other people's records before counting and pagination. Tenant health cannot be used to reconstruct a person's activity.

## Transactions

Creating, changing or deleting a check writes its audit event in the same transaction. A run creates a job and run record, executes the shared pipeline, then atomically records the outcome. A failed run keeps the job and a sanitized failure code; it does not leave a partially successful check result. A search still returns its answer if telemetry storage fails, because observability must not break retrieval.

## API contract

The BFF serves `/api/saved-queries`, `/api/checks`, `/api/checks/run`, `/api/checks/runs/{id}`, `/api/search/health?days=`, and `/api/operations`. The existing `GET /api/search/health` service probe remains distinct from historical metrics. Historical metrics include dashboard playground, saved-check and MCP search runs. An MCP client bound to a person contributes only to that person's health; an unbound service contributes to the administrator's operational aggregate. The page in the `memoryhub-ui` branch provides the visual reference, but counts and timings come from actual Core results.

## Verification

PostgreSQL tests cover tenant and principal isolation, live project membership, run comparisons, search-path parity, rollback on audit failure, job status transitions and median stage times. Browser tests cover saving a check, running it, comparing two runs and filtering failed jobs.
