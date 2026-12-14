# Changelog — memoryhub (SDK)

All notable changes to the `memoryhub` SDK package.

## [Unreleased]

- Expose MCP tool error recovery guidance through the `next_action` attribute
  on SDK exceptions.
- Document the canonical extraction guidance
  ([`prompts/extraction-guidelines.md`](../prompts/extraction-guidelines.md),
  version 1.0) in the README and the `Extractor` ABC docstring, so trace
  extractors share the same extract/skip, scope, weight, `content_type`, and
  sensitive-data rules as the server-side extraction pipelines (#686).

## [0.16.0] -- 2026-10-13

- `search(current_step_id=...)` requests localized procedural guidance and skips ranking. Omitting it leaves search unchanged, including `content_type="procedural"`.
- `get_guidance()` calls the guidance action for one step.
- `get_injection_block()` renders `result_type="guidance"` entries as prose. Previously those entries matched neither the full nor the stub branch and were dropped.

## [0.15.3] -- 2026-07-29

- Add `get_history(memory_id)` method -- fixes `memoryhub history` CLI crash (#485)

## [0.15.2] -- 2026-07-29

- Add `logical_id` as a proper field on `Memory` model (was only accessible via Pydantic extra fields)

## [0.15.1] -- 2026-07-29

- Document that `update()` produces a new UUID; old version preserved with is_current=false (#475)
- Document valid relationship types in `create_relationship()` docstring (#476)

## [0.15.0] -- 2026-07-28

- **`[local]` extra**: `pip install "memoryhub[local]"` pulls in memoryhub-cli
  and memoryhub-local for zero-infrastructure personal edition.

## [0.14.0] — 2026-06-12

- **`reconstruct()` method**: Convenience wrapper for behavioral memory
  retrieval, returning memories sorted by weight. Maps to the MCP
  `reconstruct` action.
- **`backfill_entities()` method**: Admin operation for bulk entity
  extraction on memories without extraction_status.
- **Thread operations** (from unreleased 0.13.0): Full conversation
  thread support -- `create_thread()`, `append_message()`, `get_thread()`,
  `list_threads()`, `archive_thread()`, `extract_thread()`, `fork_thread()`,
  `share_thread()`, `delete_thread()`.
- **Entity management** (from unreleased 0.12.0): `list_entities()`,
  `merge_entities()`, `rename_entity()` for entity graph operations.
  `describe_project()` for project detail retrieval.
- **Graph, curation, session, project operations**: `get_similar()`,
  `get_relationships()`, `create_relationship()`,
  `report_contradiction()`, `resolve_contradiction()`,
  `set_curation_rule()`, `list_projects()`, `create_project()`,
  `add_project_member()`, `remove_project_member()`, `get_session()`,
  `set_session_focus()`, `get_focus_history()`.

## [0.12.0] — 2026-06-08

- **`describe_project()` method (#257)**: Retrieve project details
  including members, memory counts, and description.

## [0.11.0] — 2026-06-03

- **Lint cleanup**: Fixed ruff findings (unused imports, import sorting).

## [0.10.0] — 2026-05-28

- **`graduate()` method**: Graduate a memory from project scope to
  organizational scope.
- **Lint cleanup**: Fixed 14 ruff findings (unused imports, import sorting).

## [0.9.0] — 2026-05-19

- **Obsidian export (#245)**: `export_obsidian()` method generates
  Obsidian-compatible markdown with wikilinks and frontmatter.
- **`promote()` and `checkpoint()` methods (#235, #238)**: Memory lifecycle
  operations for weight promotion and checkpoint snapshotting.
- **Content type support (#237)**: `content_type` parameter on `write()`
  and `search()` for behavioral memory classification.

## [0.8.0] — 2026-05-07

- **`list()` method (#230)**: Enumerate memories without semantic ranking.
  Supports cursor-based pagination, scope filtering, and project filtering.
- **Extraction pipeline (#240)**: `extract_preferences()`,
  `extract_decisions()`, and related helpers for agent trace observation.
  85 tests covering the extraction pipeline.

## [0.7.0] — 2026-04-29

- **BREAKING (wire format)**: `MemoryHubClient` now dispatches every
  operation through the unified `memory(action=..., options={...})` MCP
  tool introduced by the server-side consolidation in #198/#202.
  Per-action tool names (`search_memory`, `read_memory`, `write_memory`,
  `update_memory`, `delete_memory`, `report_contradiction`,
  `get_similar_memories`, `get_relationships`, `create_relationship`,
  `set_curation_rule`, `manage_session`, `manage_project`,
  `set_session_focus`, `get_focus_history`) are no longer called.
  This release **cannot** talk to a server that only exposes the legacy
  per-action tools; older releases (≤ 0.6.0) **cannot** talk to the
  primary `memory-hub-mcp` deployment. The Python API is unchanged —
  consumers only need to update the dependency pin. Tracks #210, closes
  the alias gap left by #202.

- **Stub result compatibility**: Default `content` and `owner_id` fields to
  empty strings in the `Memory` model so cache-optimized search responses
  containing stub results parse without Pydantic validation errors. Fixes
  SDK failures when used with the fipsagents framework memory connector
  (#205).

## [0.5.1] — 2026-04-14

- **Edge-case fix**: Normalize empty URL string (`""`) to `None` to avoid
  transport errors when only `api_key` is provided.

## [0.5.0] — 2026-04-12

- **API key backward-compat shim (#184)**: `api_key` and `server_url`
  constructor arguments accepted alongside the canonical `url` parameter.
- **Cache-optimized assembly (#175)**: `search()` returns results in a
  stable order that maximizes KV cache hit rates when injected into prompts.
- **Tool consolidation (#173, #174)**: `suggest_merge` and
  `get_memory_history` merged into existing tools.

## [0.4.0] — 2026-04-09

- **Campaign & domain parameter support (#164)**: Added `project_id` to all 11
  client methods for campaign enrollment verification. Added `domains` and
  `domain_boost_weight` to `search()`, and `domains` to `write()` and
  `update()` for crosscutting knowledge tagging. All parameters are optional
  with `None` defaults — existing callers are unaffected.

## [0.3.0] — 2026-04-09

- Added session focus support (#61): `set_session_focus()` and
  `get_focus_history()` methods. Two-vector retrieval via `focus` and
  `session_focus_weight` parameters on `search()`.
- Push notification support (#62): `on_memory_updated()` for Pattern E
  live subscription when enabled in `.memoryhub.yaml`.

## [0.2.0] — 2026-04-09

- **Error handling overhaul (#97)**: All MCP tools now raise `ToolError` instead
  of returning error dicts. The SDK classifies error messages by prefix into
  typed exceptions: `AuthenticationError`, `CurationVetoError`, `NotFoundError`,
  `PermissionDeniedError`, `ConflictError`, `ValidationError`.
- Prefix classifier in `_call()` with ordered matching (most specific first).

## [0.1.0] — 2026-04-05

- Initial SDK release. Typed async client wrapping the MCP tool catalog,
  OAuth 2.1 token management, `.memoryhub.yaml` auto-discovery for
  project-level retrieval defaults.

## [0.0.1] — 2026-04-05

- Release pipeline bring-up. Published scaffold package.
