# Integration test suite

The integration suite checks behavior that depends on real infrastructure. Run
it from the repository root with `make test-integration`. Install the root dev
and MCP dependencies first, as shown in the
[local development guide](../../docs/guides/local-development.md).

The helper starts PostgreSQL with pgvector, Valkey, and MinIO in local Compose,
then starts the auth service and MCP server as local HTTP processes. It applies
both database migration streams before testing and shuts down the processes
and Compose services afterward. CI uses isolated PostgreSQL and Valkey service
containers plus an ephemeral MinIO container, and runs the same helper in
external-infrastructure mode. No cluster is required.

The shared PostgreSQL database is migrated to head once and its application
tables are cleared between tests. Valkey's selected database is flushed after
each test. S3 tests use a unique temporary bucket. The migration round-trip
test creates its own uniquely named database, performs upgrade/downgrade/upgrade
there, and drops it; it never downgrades the shared suite database. The
auth-to-memory test creates a uniquely named auth client and removes it when
finished.

## Coverage map

| Test file | Behavior covered | Real services used | Mocked or substituted dependencies |
| --- | --- | --- | --- |
| `test_audit_persistence.py` | Audit events persist in the audit table and preserve event fields. | PostgreSQL | None |
| `test_auth_to_memory.py` | Creates a one-time API key through auth, registers with MCP over HTTP, writes a memory, and verifies its PostgreSQL row. | Auth HTTP service, stateful MCP HTTP service, PostgreSQL, Valkey | Deterministic mock embeddings; no external LLM |
| `test_backfill.py` | Entity backfill handles eligible, ineligible, and already processed rows. | PostgreSQL | Embedding/extraction dependencies are not contacted by these backfill cases. |
| `test_compilation_epoch.py` | Compilation epoch ordering, invalidation, and storage round trips. | PostgreSQL, Valkey | `MockEmbeddingService` |
| `test_database_workflows.py` | Reconciliation thresholds, graduation/promotion provenance, and persona JSON filters. | PostgreSQL, pgvector | Controlled vectors; only the reconciliation tiebreaker response is stubbed |
| `test_dreaming_extraction.py` | Conversation extraction persists results and failure state. | PostgreSQL | Extraction LLM response and `MockEmbeddingService` |
| `test_focused_search.py` | Focused retrieval and domain filters against stored vectors. | PostgreSQL, pgvector | `MockEmbeddingService`; no remote embedding or reranking service |
| `test_graph_neighbors.py` | Bounded graph-neighbor traversal and temporal relationship validity. | PostgreSQL | `MockEmbeddingService` |
| `test_keyword_recall.py` | Keyword recall and ranking through PostgreSQL text search. | PostgreSQL | Deterministic mock embeddings |
| `test_migrations.py` | Revision graph integrity plus a real upgrade-to-head, downgrade-one, upgrade-to-head round trip. | PostgreSQL in a disposable database | None |
| `test_pgvector.py` | Vector storage, cosine ranking, curation, and graph query behavior. | PostgreSQL, pgvector | `MockEmbeddingService` |
| `test_procedural_content_type.py` | Procedural content types and their PostgreSQL constraints. | PostgreSQL | `MockEmbeddingService` |
| `test_procedural_guidance.py` | Procedural graph traversal and generated guidance inputs. | PostgreSQL | `MockEmbeddingService` and a capturing guidance generator |
| `test_push_broadcast.py` | Broadcast targeting, focus filtering, and producer queue behavior. | PostgreSQL, pgvector, Valkey | `MockEmbeddingService` |
| `test_push_subscriber.py` | Subscriber delivery, BRPOP timeout handling, retry after transport failure, and cancellation cleanup. | Valkey | Connected MCP session represented by a recording test double |
| `test_s3_hydration.py` | Large-memory spill and hydration through the MCP read path. | PostgreSQL, MinIO | MCP database-session plumbing is redirected to the test session |
| `test_search_expiry.py` | Current-temporal search excludes memories whose `relevant_until` has passed. | PostgreSQL, pgvector | `MockEmbeddingService` |
| `test_tenant_isolation.py` | Tenant boundaries on memory, search, and graph SQL queries. | PostgreSQL, pgvector | `MockEmbeddingService` |

## Running against external services

External mode is for dedicated integration infrastructure only. Set
`MEMORYHUB_INTEGRATION_INFRA=external` and `MEMORYHUB_INTEGRATION_ISOLATED=1`,
provide the database, Valkey, and S3 settings accepted by
[`conftest.py`](conftest.py), and set
`MEMORYHUB_MIGRATION_DB_ADMIN_URL` to a PostgreSQL superuser URL for that
isolated database server. The migration round-trip creates a fresh database
and installs the pgvector extension there, which requires superuser access.
The helper starts the auth and MCP processes locally and stops them when the
run ends.
