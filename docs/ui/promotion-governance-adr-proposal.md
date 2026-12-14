# Proposed ADR: Memory publication ownership and reviewer scope

- **Status:** Proposed; needs product and maintainer decision
- **Date:** 2026-12-14
- **Related work:** PR #749 review queue

## Context

A promotion request copies a memory into a wider scope. The published copy keeps
the original owner, while the reviewer is recorded as the decision maker. A
project publication also changes who can read the content, so approval must be
limited to a reviewer with a current management grant for that project. The
grant is checked again while the project and membership rows are locked.

The current implementation allows platform Admins to approve publication of a
personal memory. A project-targeted publication additionally requires the
reviewer to have a current project-manager role. A regular project manager who
is not a platform Admin cannot approve a personal-memory promotion.

## Decision to make

Should a project manager be allowed to approve a personal-memory publication
to their own project, or should all personal-memory publication remain
platform-Admin-only?

## Options

1. **Keep the current rule (recommended for this change).** Only platform
   Admins can approve personal-memory publication. For a project target, the
   Admin must also hold a live manager grant for that project.
2. **Delegate project-targeted publication.** A project manager may approve a
   personal memory into a project they manage, after seeing and explicitly
   accepting its content. Organizational publication remains
   platform-Admin-only.
3. **Delegate all targets.** Project managers can approve project publication,
   and a separate organizational governance role controls organizational
   publication.

## Consequences of the recommended rule

- Ownership and provenance stay attached to the original author.
- A stale reviewer authorization cannot publish into a project after their
  manager membership has been removed.
- Personal-memory publication remains centrally governed, at the cost of
  requiring a platform Admin for project-only sharing.
- Changing the rule later needs explicit authorization checks and tests for
  each target scope; the decision must not be inferred from a cached `Access`
  snapshot.

## Follow-up

Record the product decision in a tracked issue, then change this proposal to
Accepted or revise the authorization policy and tests to match that decision.
