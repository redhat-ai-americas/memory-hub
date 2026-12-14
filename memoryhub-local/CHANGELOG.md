# Changelog -- memoryhub-local

All notable changes to the `memoryhub-local` package.

## [Unreleased]

- Align the dreaming extraction prompt with the canonical extraction guidance
  ([`prompts/extraction-guidelines.md`](../prompts/extraction-guidelines.md),
  version 1.0): no-secrets/sensitive skip rules, no unsupported inferences,
  qualifier and time-horizon preservation, and an optional `content_type`
  field per extraction (#686).
- **Fixed**: extracted memories were stored with the non-canonical
  `content_type="declarative"`. Extraction now honors the model-supplied
  `content_type` (one of `experiential`/`knowledge`/`behavioral`/`procedural`,
  normalized with an `experiential` fallback), and the write path's default
  matches the cluster edition's `experiential` instead of the stale
  `declarative` label (#686).
- The `memory` tool's `content` description references the canonical
  extraction guidance, matching the cluster edition's tool description (#686).

## [0.2.1] -- 2026-07-29

- Fix: include `logical_id` in read, write, and update tool responses

## [0.2.0] -- 2026-07-29

- Fix: graph edges now follow version chain on memory update (#472)
- Add `logical_id` column -- stable identity across all versions of a memory
- Pre-generate UUID in `update_memory` for reliable edge re-pointing
- Pre-generate UUID in `create_memory` for `logical_id = id` consistency
- New Alembic migration `002_add_logical_id` (auto-applied on server start)

## [0.1.0] -- 2026-07-28

Initial release. Personal edition of MemoryHub -- agent memory without infrastructure.

- SQLite backend with WAL mode, brute-force KNN via sqlite-vec, FTS5
- RecallBackend protocol with SQLiteBackend and PostgresBackend implementations
- FastMCP server (stdio) with 4 tools: register_session, memory, thread, admin_memory
- ONNX embeddings (Granite Embedding Small English R2, 384 dim, CPU-only)
- Extraction pipeline with MCP sampling and windowed processing
- On-connect dreaming (automatic extraction on session start)
- Alembic migrations with batch-mode SQLite support
- Versioned memory with full history
- Graph relationships (relate, relationships, similar)
- Contradiction detection (report action)
- Thread operations (create, append, get, list, archive, delete, extract)
- Admin moderation (quarantine, restore, hard_delete)
