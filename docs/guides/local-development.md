# Local Development

MemoryHub has two shipped editions and three useful development paths:

1. **Personal edition** — SQLite-backed, no infrastructure, and stdio MCP.
2. **Local full-stack mode** — the cluster edition's governed PostgreSQL stack
   running on a laptop with Compose, an HTTP MCP server, and the dashboard UI.
3. **Cluster edition** — the complete OpenShift deployment described in the
   [cluster install guide](cluster-install.md).

Local full-stack mode is a development mode of the cluster edition. It is not
a third product edition.

## Feature comparison

| Component or feature | Personal edition | Local full-stack mode | Cluster edition |
| --- | --- | --- | --- |
| Database | SQLite | PostgreSQL + pgvector | PostgreSQL + pgvector |
| MCP transport | stdio | Streamable HTTP | Streamable HTTP |
| Dashboard UI | No | Yes | Yes |
| Authentication and multi-tenancy | No | Local API-key auth; single local stack | Yes |
| MinIO object storage | No | No | Yes |
| Valkey queues and notifications | No | Optional Compose profile | Yes |
| Embedding model | Local ONNX model | Not included in the local stack | Cluster model service |
| Reranker model | No | Not included in the local stack | Cluster model service |
| OpenShift deployment | No | No | Yes |

The local Compose defaults are intended for development only. To override the
database password, admin keys, or the MCP-to-auth-service key, export
`MEMORYHUB_DB_PASSWORD`, `MEMORYHUB_ADMIN_KEY`, `AUTH_ADMIN_KEY`, or
`AUTH_INTERNAL_SERVICE_KEY` before running `make local-install` or
`make local-auth-up`.

## Prerequisites

- Python 3.11+
- Git
- Docker Compose or Podman Compose
- Node.js 20+ and npm when using the Vite development server

The `make local-install` build uses publicly accessible Red Hat UBI images, so
you do not need to run `docker login` first.

## Personal edition

Use the personal edition when you need a lightweight, single-user setup:

```bash
pip install "memoryhub[local]"
claude mcp add memoryhub -- memoryhub mcp
```

This edition stores memories in SQLite and runs MCP over stdio. It does not
start PostgreSQL, the dashboard, or the governed cluster services.

## Local full-stack mode

The root Makefile manages a persistent PostgreSQL + pgvector database, the MCP
server in streamable-HTTP mode, and the dashboard BFF serving the built React
frontend.

```bash
make local-install
```

The command:

1. Creates the root Python environment when needed.
2. Prepares the MCP and UI build contexts.
3. Starts PostgreSQL with a persistent named volume.
4. Runs the core and auth-service Alembic migrations.
5. Builds and starts the auth service and MCP HTTP service.
6. Builds and starts the UI BFF and frontend.

The services are available at:

| Service | URL |
| --- | --- |
| Dashboard | http://localhost:8080 |
| MCP | http://localhost:18080/mcp/ |
| Auth service | http://localhost:18081 |
| PostgreSQL | localhost:5432 |

After the first setup, use:

```bash
make local-up
make local-logs
make local-down
```

`make local-down` removes the containers but preserves the
`memoryhub-local-postgres` volume. Data therefore survives an up/down cycle.

The local Compose file is `compose.yaml`. The stack uses the example user
configuration at `memory-hub-mcp/dev-users.example.json`; it is suitable for
development only.

When running the MCP process directly, copy the example file first if you want
to use your own local API keys:

```bash
cp memory-hub-mcp/dev-users.example.json memory-hub-mcp/dev-users.json
```

### Local auth service

The auth service starts as part of the default local stack. OAuth SSO is not
configured locally, but the service stores API keys created in the UI and MCP
validates those keys through the auth service. The file-backed keys in
`dev-users.example.json` continue to work as a local fallback.

If the database and UI are already running and you only need to start auth:

```bash
make local-auth-up
```

This runs the auth migrations and starts the service at `http://localhost:18081`.

#### Troubleshooting: `uuid_generate_v4()` is missing

If `make local-install` or `make local-auth-up` fails during the auth migration
with an error like:

```text
function uuid_generate_v4() does not exist
```

the PostgreSQL `uuid-ossp` extension is not enabled in the database used by
the auth migration. The auth schema uses `uuid_generate_v4()` for generated
IDs. The core schema migration normally enables the extension; if this occurs
during `make local-install`, verify that the core migration reached the Compose
database as described below. `make local-auth-up` assumes the database has
already been initialized by `make local-install`.

```bash
make local-install
# or, if you were starting only auth:
make local-auth-up
```

The Compose warning `No services to build` is unrelated and does not cause this
database error. Activating the repository's Python virtual environment is also
not required; `make local-install` creates and uses it for the core migrations.

#### Troubleshooting: UI graph returns HTTP 500

If the UI reports `Failed to load graph` and the API error mentions that the
`memory_nodes` relation does not exist, check that the core migrations reached
the Compose PostgreSQL database. On macOS, `localhost` may resolve to IPv6
`::1` first, while Compose publishes PostgreSQL on IPv4. If another local
PostgreSQL server is listening on `::1:5432`, the host-side migration command
may reach that server instead of the Compose database. Check the listener with
`lsof -nP -iTCP:5432 -sTCP:LISTEN`. Stop or reconfigure the other server before
running `make local-install`, or apply the core migrations directly to the
Compose database with the published IPv4 address:

```bash
MEMORYHUB_DB_HOST=127.0.0.1 \
MEMORYHUB_DB_PORT=5432 \
MEMORYHUB_DB_NAME=memoryhub \
MEMORYHUB_DB_USER=memoryhub \
MEMORYHUB_DB_PASSWORD="${MEMORYHUB_DB_PASSWORD:-memoryhub-local}" \
  .venv/bin/alembic -c alembic.ini upgrade head
```

Then refresh the UI. Confirm the core schema exists with
the following command:

```bash
docker-compose -f compose.yaml exec postgres psql -U memoryhub -d memoryhub \
  -c "SELECT to_regclass('public.memory_nodes');"
```

Valkey is also available as an optional Compose profile for queue and
notification development:

```bash
podman compose --profile valkey -f compose.yaml up -d valkey
```

The local dashboard uses a static, single-user development identity, not an
interactive login: every request acts as `MEMORYHUB_UI_LOCAL_USER` (default
`local-admin`). It ignores incoming identity headers. To test another role,
change the configured user and access lists and restart the BFF. The
`Principal`/`Access` authorization policy is shared with OpenShift; see
[dashboard human access](../ui/human-access.md#local-development).

### Vite development mode

For frontend development with hot reload, keep the local BFF running on port
8080 and start Vite separately.

For a standalone BFF, set this in its environment **before starting or
restarting the BFF** (alongside its database and local identity settings):

```bash
export MEMORYHUB_CORS_ORIGINS=http://localhost:3000
```

Compose already sets `MEMORYHUB_CORS_ORIGINS=http://localhost:3000` on the UI
service. The explicit origin lets the CSRF guard accept state-changing
requests proxied from Vite; without it those requests can return `403`.

Then start the frontend in another terminal:

```bash
cd memoryhub-ui/frontend
npm install
npm run dev
```

Vite listens on port 3000 and proxies `/api` to the local BFF at
`http://localhost:8080`.

The default Compose UI service uses the pre-built frontend served by the BFF.
This is the single-process mode used when no Vite development server is
needed.

### Local MCP HTTP mode without Compose

The MCP project also exposes a direct local HTTP target:

```bash
cd memory-hub-mcp
make run-local-http
```

Set the normal `MEMORYHUB_DB_*` variables first if the database is not being
provided by the local Compose stack.

## Integration tests

The integration test Compose file remains intentionally ephemeral: it uses
tmpfs for PostgreSQL and Valkey so test runs do not retain state.

```bash
podman compose -f tests/integration/compose.yaml up -d
make test-integration
podman compose -f tests/integration/compose.yaml down
```

Use `docker compose` instead when Docker is the local container runtime.
Development uses the persistent root `compose.yaml`; integration tests use a
separate disposable database.

## Cluster edition

For the full OpenShift deployment, see the [cluster install guide](cluster-install.md).
The cluster path includes PostgreSQL, MinIO, Valkey, embedding and reranker
models, the auth service, the MCP server, and the dashboard UI.



Summary
Branch: fix/605-integration-plugin-ci (off origin/main), commit 5c959f3 — ci: Run integration plugin test suites in CI (#605), 82 insertions in test.yml.

What it adds:

integration-plugin-changes job — runs the dorny/paths-filter gate on integrations/** and discovers the package matrix at run time (find integrations -maxdepth 2 -name package.json). New host directories are picked up automatically; integrations/common (no manifest) is correctly skipped since both adapters' vitest suites run its tests. On non-PR events it forces changed=true so main pushes always run the tests.

integration-plugin-tests job — matrix from the discovered list, per package: npm ci → npm run typecheck --if-present → npm test → npm run build --if-present, with per-package npm caching. The typecheck and build steps cover what vitest never sees (tsc errors, and the .md?raw loader that only executes at tsup build time — the exact gap #605 flagged as "worth deciding").

Tests Status aggregate — now needs both new jobs and implements the #603 trap fix: when the filter says integrations/** changed, anything other than success (failure, cancellation, wrongful skip) turns the aggregate red. Skipped-because-no-changes still passes.

Validated: YAML parses with all 8 jobs in place; the discovery pipeline dry-runs to ["openclaw","opencode"] on a mock tree containing a manifest-less common/ directory. Both adapters' full suites (167 tests) passed locally earlier today.

One thing I can't verify locally: the workflow's runtime behavior on GitHub's side — the find -printf/jq syntax is GNU-flavored (correct for ubuntu-latest) and the expression syntax follows GH Actions conventions, but the first push is the real test.

When you're ready: I can push the branch and open the PR against redhat-ai-americas/memory-hub (it'll be the first PR the new job actually gates, since it touches integrations/**... well, it touches .github/ — the gate won't fire for this PR itself, but it will for #626 once merged). And move #605 to In Progress on the board whenever gh is available.