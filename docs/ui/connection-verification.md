# Connection guide and verification

The Connect page reads the public MCP and authentication URLs configured by
the deployment. It also lists only the signed-in person's linked agents and
direct project memberships. Credentials are entered on the agent host; the
dashboard does not create or retain them.

`POST /api/verify/run` checks the configured public URLs, auth-service admin
API, an active linked client, and current project access. Host tool discovery
and cross-session recall are explicitly `not_run`: a dashboard request cannot
observe them on the agent host. The result state is `partial` when all checks
that ran passed but host checks remain. A configured URL passing this check
does not prove that the endpoint is reachable from the agent host.

Each result is stored as a `connection.checked` audit event in the request's
transaction. `GET /api/verify` reads at most the 20 most recent results for
the signed-in person and tenant. Administrators cannot read these personal
checks. Stored results contain statuses and operational guidance, with no
tokens, keys or free-form agent-host output.
