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

The integration Compose file is intentionally ephemeral: PostgreSQL and
Valkey use tmpfs, and MinIO stores data only for the run. The helper starts
those services, applies the core and auth database migrations, starts the auth
service and MCP server as local processes, runs the tests, and cleans up the
processes and containers. Alembic round-trip coverage creates a uniquely named
database on that disposable PostgreSQL service, then drops it even when a
migration step fails.

```bash
pip install -e ".[dev]"
pip install -r memory-hub-mcp/requirements.txt
make test-integration
```

For externally managed integration services, set
`MEMORYHUB_MIGRATION_DB_ADMIN_URL` to a PostgreSQL superuser URL for the
isolated test PostgreSQL service. The migration round-trip creates a fresh
database and installs pgvector in it, which requires superuser access. The
external integration runner requires `MEMORYHUB_INTEGRATION_ISOLATED=1` and
this URL before it runs. The migration round-trip never downgrades the shared
integration database.

In CI, PostgreSQL and Valkey are GitHub service containers and MinIO runs in an
ephemeral container; the same helper starts auth and MCP against those
services. Development uses the persistent root `compose.yaml`; integration
tests use separate disposable services and a separate migration-test database.

## Cluster edition

For the full OpenShift deployment, see the [cluster install guide](cluster-install.md).
The cluster path includes PostgreSQL, MinIO, Valkey, embedding and reranker
models, the auth service, the MCP server, and the dashboard UI.
