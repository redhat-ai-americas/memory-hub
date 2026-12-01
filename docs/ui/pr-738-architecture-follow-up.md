# PR 738 Architecture Follow Up

## Review note

PR #738 has been approved and merged. The implementation establishes the
current database access direction: shared SQL belongs in Core query modules,
Core services own domain workflows and transaction-sensitive mutations, and
transport adapters remain thin. The existing query-boundary document records
the practical rules, but the architectural decisions should be captured in a
formal ADR and reflected consistently across the architecture documentation.

This note records the follow-up. Creating the GitHub issue and writing the ADR
are separate tasks.

## Follow-up issue

Create a separate issue to formalize the decisions from PR #738 as an
Architecture Decision Record and update the related architecture documents.

Suggested issue title:

> Formalize Core data access boundaries and transaction ownership in an ADR

## Proposed ADR scope

The ADR should document:

- Core query modules as the owner of reusable reads, filters, joins, tenant
  predicates, visibility predicates, pagination and shared SQL fragments.
- Core services as the owner of domain workflows, business invariants and
  transaction-sensitive mutations.
- Transport adapters as thin layers responsible for input validation,
  authorization context, error mapping, response shaping and the outer
  transaction boundary.
- The permitted use of SQLAlchemy in Core services when persistence is
  specific to a workflow and does not duplicate a shared query operation.
- The requirement that each shared operation has one clear owner and that
  HTTP and MCP reuse the same Core operation when behavior is intended to be
  identical.
- Audit atomicity: mutation and required audit event commit together, while
  an audit or commit failure rolls the mutation back.
- The separation of transport authorization from Core domain invariants.
- Tenant isolation, visibility policy ownership and the permitted dependency
  direction between BFF, Core policy, Core queries, Core services and the
  database.

## Architecture documentation updates

Review and update, as applicable:

- `docs/ui/query-boundary.md` — make the ownership rules and transaction
  semantics the canonical reference.
- `docs/ARCHITECTURE.md` — add the Core query/service boundary and transport
  dependency direction to the system-level architecture.
- `docs/design/governance.md` — align governance and audit transaction
  language with the ADR.
- Any feature-specific architecture documents that currently describe direct
  database access in adapters or duplicate persistence logic.

## Acceptance criteria for the follow-up issue

- The ADR is merged and linked from the canonical architecture documentation.
- The ownership rules are stated consistently across the updated documents.
- Architecture tests cover the permitted dependency direction and reject SQL
  or persistence construction in transport adapters.
- The documentation distinguishes legitimate Core service persistence from
  duplicated shared data access.
- The examples include both a successful mutation-plus-audit commit and the
  rollback path when audit persistence fails.
- No additional feature refactor is required solely to complete the ADR and
  documentation update.
