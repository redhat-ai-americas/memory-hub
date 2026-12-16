# Proposed ADR: Memory publication ownership, scope, and reviewer authority

- **Status:** Proposed; needs product and maintainer decision
- **Date:** 2026-12-16
- **Related work:** PR #749 review queue (#719, #730)
- **Tracking issue:** design review of owner and scope assignment for published memories, filed as the PR #749 follow-up

## Context

A promotion request copies a memory into a broader scope. Promotion creates a new memory and leaves the source memory unchanged. The people involved can all differ: the requester, the source owner, the target-scope owner, the reviewer, and the promoting actor.

PR #749 keeps the existing promotion behaviour. This proposal records that behaviour and the open questions about it, so they can be settled in a design review without blocking the review queue.

## Current behaviour (as of PR #749)

### Ownership and provenance of the published copy

| Field | Personal source (`user` scope) | Non-personal source (for example `project` → `organizational`) |
| --- | --- | --- |
| `owner_id` | The requester. The requester must still own the source when the decision is applied, so this is the source owner. | The requester (`promoted_by`). The source owner is not carried over. |
| `metadata.promoted_from` | `source_id`, `promoted_by` (requester), `promoted_at` | Same |
| `derived_from` relationship | Copy → source, recorded for the requester | Same |
| `actor_id`, `driver_id` | Not populated | Not populated |
| Reviewer | Recorded on the review request (`decided_by`) and the `request.decided` audit event, not on the memory | Same |

### Scope conventions the copy inherits

- **Project:** visibility comes from project membership and `scope_id`.
- **Organizational:** visibility is tenant-wide. Existing organizational memories default `owner_id` to the calling identity.
- **Enterprise:** no established convention for `owner_id` or `scope_id`.

### Reviewer authority

- Only platform Admins decide publication requests. A project manager who is not a platform Admin cannot approve a personal-memory publication.
- A project-targeted publication also requires the Admin's live manager grant for that project. The grant is rechecked while the project and membership rows are locked, so a reviewer who lost the grant after the request-scoped `Access` snapshot was loaded cannot publish.
- Organizational publication requires the Admin's organizational write grant.
- The queue list returns request metadata only. Memory content is returned only by the detail view, which records `request.read`. A personal source is shown only for an open promotion request to a project the Admin may decide.

## Decisions to make

1. **Owner of the published copy.** Should it be the source owner, the requester, a steward of the target scope, or a service identity? Should the rule differ between personal and non-personal sources?
2. **Actor and driver.** Should the copy record the requester as `actor_id`, and the reviewer or calling agent as `driver_id`, so that it matches memories written directly?
3. **Organizational and enterprise conventions.** What `owner_id` and `scope_id` should organizational and enterprise memories use, for publication and for direct writes?
4. **Lifecycle after ownership changes.** What happens to a published copy when its owner leaves the tenant or loses project membership? Who may then update, retire, or delete it?
5. **Reviewer authority for personal-memory publication.** Platform Admins only, or project managers as well? See the options below.

### Options for decision 5

1. **Keep the current rule (recommended for PR #749).** Only platform Admins approve personal-memory publication. For a project target, the Admin must also hold a live manager grant for that project.
2. **Delegate project-targeted publication.** A project manager may approve publication of a personal memory into a project they manage, after seeing and explicitly accepting its content. Organizational publication remains platform-Admin-only.
3. **Delegate all targets.** Project managers approve project publication, and a separate organizational governance role controls organizational publication.

## Consequences of keeping the current behaviour

- A personal memory keeps its author as owner. A non-personal memory published to a broader scope becomes owned by the requester, not by the source owner.
- The copy has no `actor_id` or `driver_id`. Provenance depends on `promoted_from`, `derived_from`, and the review audit trail.
- A stale reviewer authorization cannot publish into a project after the reviewer's manager membership has been removed.
- Personal-memory publication stays centrally governed, at the cost of needing a platform Admin for project-only sharing.
- Changing any of these rules later needs explicit authorization checks, a migration or backfill plan for existing copies, and tests for each target scope. The rule must not be inferred from a cached `Access` snapshot.

## Follow-up

Settle the decisions above in the tracking issue. Then mark this proposal Accepted, or revise the promotion service, the authorization policy, and their tests to match the decision.
