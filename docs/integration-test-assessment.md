# Integration Test Suite Assessment

## What Currently Exists

11 files, ~4,000 lines in `tests/integration/`:

| File | Coverage |
|---|---|
| `test_pgvector.py` | Cosine similarity, embedding storage, dedup, GIN array queries, rollback |
| `test_tenant_isolation.py` | Cross-tenant SQL isolation for read/search/relationship/curation |
| `test_focused_search.py` | Two-vector retrieval, domain boost, pivot detection, campaign-scoped search |
| `test_compilation_epoch.py` | Compile→store→apply pipeline against real Valkey |
| `test_push_broadcast.py` | Valkey LPUSH/BRPOP roundtrip, cosine-filtered delivery |
| `test_keyword_recall.py` | tsvector keyword recall, RRF scoring |
| `test_procedural_guidance.py` | 2-hop graph walk, cross-tenant procedural isolation |
| `test_procedural_content_type.py` | Alembic check constraint, pg content type enforcement |
| `test_audit_persistence.py` | Audit event write/deny/fire-and-forget |
| `test_backfill.py` | Backfill candidate detection and scan ordering |
| `test_migrations.py` | Alembic graph structure (no dangling revisions, single head) — no DB involved |

Also present but never run in CI:
- `memoryhub-auth/tests/integration/test_pkce_e2e.py` — PKCE/OIDC browser flow, manual against live cluster only
- `memoryhub-ui/tests/integration/test_search_e2e.py` — BFF search e2e, `@pytest.mark.deployed`, skipped in CI

---

## Critical Gaps

**1. `collect_graph_neighbors` recursive CTE — no integration test**

The function that walks the memory graph has no integration test. Unit tests mock the database call entirely because the CTE uses `uuid[]` casts and `unnest()` that SQLite cannot handle. The actual SQL — including the recursive traversal, depth bounding, tenant filter, and GIN index interaction — has never been run against real PostgreSQL in any test.

**2. Dreaming extraction pipeline — no integration test**

The core memory write path (`ConversationThread` → `extract_from_thread` → `MemoryNode` rows written to PostgreSQL) has no integration test. This is the most important data-write path in the system and it has never been exercised against a real database.

**3. S3 content spill — no integration test**

No test exercises the full content spill roundtrip: write a large memory that crosses `s3_threshold_bytes` → spill to real MinIO → read back via `memory(action="read", hydrate=True)` → verify content matches. The golden test for S3 survival described in CLAUDE.md is entirely manual.

---

## High-Priority Gaps

**4. Reconciliation dedup thresholds — not tested against real cosine scores**

The 0.98-skip / 0.80-tiebreaker thresholds that control whether a memory is skipped or updated have never been verified against actual pgvector cosine output. Real embeddings could produce different boundary behavior than the fixed floats used in unit tests.

**5. Graduation and promotion graph edges — not tested on real PostgreSQL**

Both services write `derived_from` graph edges with UUID ARRAY columns. These have the same PostgreSQL-specific type risks as the graph CTE gap but no integration test covers them.

**6. Persona compilation — no integration test**

`persona.py` runs compound JSONB filters and writes provenance edges against real PostgreSQL. No integration test exists for any part of this path.

---

## Quality Issues in Existing Integration Tests

**7. `test_audit_persistence.py` — wrong port default and no cleanup**

This file defines its own `db_session` fixture instead of using `async_session` from conftest. The conftest defaults to port `15433` (the compose file); this fixture defaults to `5432`. On a fresh dev machine without `MEMORYHUB_DB_PORT` set, the two fixtures silently connect to different databases. The fixture also does no cleanup, so audit rows accumulate across runs.

Fix: delete the custom fixture and use `async_session` from conftest.

**8. Conftest `_TRUNCATE_TABLES` misses 12 tables**

Only 4 tables are truncated between tests: `memory_relationships`, `curator_rules`, `memory_nodes`, `audit_log`. Never cleared: `campaigns`, `campaign_memberships`, `contradiction_reports`, `conversation_threads`, `conversation_messages`, `conversation_extractions`, `conversation_extraction_failures`, `projects`, `project_memberships`, `reconciliation_decisions`, `role_assignments`, `purge_log`. This doesn't cause failures today, but adding any of the gap tests above will produce silent cross-test pollution.

**9. `test_focused_search.py` campaign tests bypass real campaign access control**

Tests inject `scope=CAMPAIGN, owner_id=campaign_id` directly without creating a `Campaign` row. This validates the query layer but not the membership filter or access control path.

**10. `test_migrations.py` has no SQL execution**

This file parses revision files with AST to check graph connectivity but never runs `alembic upgrade head`. A syntax error in a migration SQL statement passes these tests and only fails at deploy time.

---

## Missing Test Categories Entirely

**Alembic downgrade roundtrip (`downgrade -1` → `upgrade head`)**

No integration test verifies that migrations are reversible. CLAUDE.md documents a real incident where a stale `alembic_version` marker after a backup restore caused `upgrade head` to fail on duplicate columns. A downgrade integration test would have caught this.

**Auth → MCP → memory e2e in CI**

No automated integration test crosses the auth → MCP → memory service boundary. API key issuance by `memoryhub-auth` → acceptance by `memory-hub-mcp` → real memory write to PostgreSQL has never run in CI.

**Temporal `relevant_until` expiry at the SQL layer**

No integration test verifies that memories with a past `relevant_until` value are excluded from `search_memories` results on real PostgreSQL.

**Push subscriber delivery loop against real Valkey**

`test_push_broadcast.py` covers the producer side. The consumer's `BRPOP` timeout behavior and delivery-failure retry logic have never been tested against real Valkey.

---

## Priority Summary

| Priority | Item |
|---|---|
| Critical | Graph CTE (`collect_graph_neighbors`) not integration-tested |
| Critical | Dreaming extraction never touches real PostgreSQL |
| Critical | S3 content spill has no integration or CI coverage |
| High | Reconciliation cosine thresholds untested against real pgvector |
| High | Conftest TRUNCATE list misses 12 tables (future pollution risk) |
| High | `test_audit_persistence.py` wrong port default + no cleanup |
| High | Graduation/promotion graph edges not tested on real PostgreSQL |
| Medium | No automated auth → MCP → memory cross-service test in CI |
| Medium | Alembic downgrade path never verified |
| Medium | Temporal expiry not enforced at SQL layer in any test |
| Low | Push subscriber BRPOP retry loop not tested against real Valkey |
