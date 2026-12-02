# Content moderation operations

The browser and detail pages read their available actions from the Core
memory view. The BFF forwards requested changes to Core and maps domain
errors to HTTP responses. Core repeats authorization under row locks.

`POST /api/memories/bulk` accepts `weight` as an action with a numeric
`weight` in `[0, 1]`. A successful item creates a normal memory version
through `services.memory.update_memory`, retaining the original embedding
when content has not changed. Hidden, unavailable or stale items are returned
in `errors` with an opaque code. Successful versions and audit events commit
once. An audit failure rolls back every version in that request.

Bulk soft deletion uses `services.memory.prepare_memory_delete` and
`stage_memory_delete` for each item. A savepoint prevents a denied item from
partially changing its version and branch closure. The response lists each
success and each item failure. If every item fails, the HTTP response uses
the corresponding error status. Audit insertion failures abort the entire
request. Quarantine and release retain their existing all-or-nothing
preflight contract.

The memory detail never emits the source field when content is redacted.
Restore and hard delete continue to require a review request and another
reviewer's decision.
