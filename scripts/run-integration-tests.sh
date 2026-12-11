#!/usr/bin/env bash
# Runs integration tests against either local Compose services or externally
# managed services. External mode requires isolated disposable DB, Valkey,
# and S3-compatible storage.
# Usage: ./scripts/run-integration-tests.sh
# External mode: MEMORYHUB_INTEGRATION_INFRA=external with MEMORYHUB_DB_*,
# MEMORYHUB_MIGRATION_DB_ADMIN_URL, MEMORYHUB_VALKEY_URL, MEMORYHUB_S3_*, and
# MEMORYHUB_INTEGRATION_ISOLATED=1 set in the environment.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$REPO_ROOT/tests/integration/compose.yaml"
VENV="$REPO_ROOT/.venv"
INTEGRATION_INFRA="${MEMORYHUB_INTEGRATION_INFRA:-compose}"
COMPOSE_STARTED=0
AUTH_PID=""
MCP_PID=""
SERVICE_TMP_DIR=""

if [[ -x "$VENV/bin/python" ]]; then
  PYTHON_BIN="$VENV/bin/python"
else
  PYTHON_BIN="$(command -v python)"
fi

cleanup() {
  local exit_code=$?
  local cleanup_exit_code=0

  # Avoid running this trap again when this function exits the shell.
  trap - EXIT

  for pid in "$MCP_PID" "$AUTH_PID"; do
    if [[ -n "$pid" ]]; then
      kill "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
    fi
  done

  if [[ -n "$SERVICE_TMP_DIR" ]]; then
    rm -rf -- "$SERVICE_TMP_DIR"
  fi

  if (( COMPOSE_STARTED )); then
    echo "Stopping integration test services..."
    if podman-compose -f "$COMPOSE_FILE" down; then
      :
    else
      cleanup_exit_code=$?
      echo "Failed to stop the integration test services." >&2
      if (( exit_code == 0 )); then
        exit_code=$cleanup_exit_code
      fi
    fi
  fi

  exit "$exit_code"
}

trap cleanup EXIT

if ! "$PYTHON_BIN" -c 'import fastapi, fastmcp, uvicorn' >/dev/null 2>&1; then
  echo "Integration service dependencies are missing from $PYTHON_BIN." >&2
  echo "Install them with: $PYTHON_BIN -m pip install -e '.[dev]' -r memory-hub-mcp/requirements.txt" >&2
  exit 2
fi

case "$INTEGRATION_INFRA" in
  compose)
    # Always use local ports in Compose mode, even if the caller has cluster
    # connection variables in their shell environment.
    export MEMORYHUB_INTEGRATION_POSTGRES_PASSWORD="$("$PYTHON_BIN" -c 'import secrets; print(secrets.token_hex(32))')"
    export MEMORYHUB_INTEGRATION_S3_ACCESS_KEY="mh$("$PYTHON_BIN" -c 'import secrets; print(secrets.token_hex(8))')"
    export MEMORYHUB_INTEGRATION_S3_SECRET_KEY="$("$PYTHON_BIN" -c 'import secrets; print(secrets.token_hex(32))')"
    export MEMORYHUB_DB_HOST=localhost
    export MEMORYHUB_DB_PORT=15433
    export MEMORYHUB_DB_USER=memoryhub
    export MEMORYHUB_DB_PASSWORD="$MEMORYHUB_INTEGRATION_POSTGRES_PASSWORD"
    export MEMORYHUB_DB_NAME=memoryhub
    export MEMORYHUB_MIGRATION_DB_ADMIN_URL="postgresql://memoryhub:${MEMORYHUB_DB_PASSWORD}@localhost:15433/postgres"
    export MEMORYHUB_VALKEY_URL=redis://localhost:16379/0
    export MEMORYHUB_S3_ENDPOINT=localhost:19000
    export MEMORYHUB_S3_ACCESS_KEY="$MEMORYHUB_INTEGRATION_S3_ACCESS_KEY"
    export MEMORYHUB_S3_SECRET_KEY="$MEMORYHUB_INTEGRATION_S3_SECRET_KEY"
    export MEMORYHUB_S3_SECURE=false

    COMPOSE_STARTED=1
    echo "Starting PostgreSQL + pgvector + Valkey + MinIO..."
    podman-compose -f "$COMPOSE_FILE" up -d --wait
    echo "Waiting for MinIO readiness..."
    for attempt in {1..30}; do
      if curl --fail --silent http://localhost:19000/minio/health/ready >/dev/null; then
        break
      fi
      if (( attempt == 30 )); then
        echo "MinIO did not become ready." >&2
        exit 1
      fi
      sleep 1
    done
    if ! "$PYTHON_BIN" -c '
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.request import urlopen

with urlopen("http://localhost:19000/minio/health/ready", timeout=5) as response:
    date_header = response.headers.get("Date")
if not date_header:
    raise SystemExit("MinIO health response did not include a Date header")
server_time = parsedate_to_datetime(date_header).astimezone(UTC)
skew_seconds = abs((datetime.now(UTC) - server_time).total_seconds())
limit_seconds = 10 * 60
if skew_seconds > limit_seconds:
    raise SystemExit(f"MinIO and host clocks differ by {skew_seconds:.0f} seconds")
'; then
      echo "MinIO's clock is too far from the host clock for signed S3 requests." >&2
      echo "Synchronize the host/Podman machine clock, then rerun the integration tests." >&2
      exit 1
    fi
    ;;
  external)
    if [[ "${MEMORYHUB_INTEGRATION_ISOLATED:-}" != "1" ]]; then
      echo "External integration services are isolated-only: tests truncate database tables, flush the selected Valkey database, and create/remove a dedicated MinIO bucket." >&2
      echo "Set MEMORYHUB_INTEGRATION_ISOLATED=1 only when these endpoints are dedicated to integration tests." >&2
      exit 2
    fi
    : "${MEMORYHUB_DB_HOST:?Set MEMORYHUB_DB_HOST for external mode}"
    : "${MEMORYHUB_DB_PORT:?Set MEMORYHUB_DB_PORT for external mode}"
    : "${MEMORYHUB_DB_USER:?Set MEMORYHUB_DB_USER for external mode}"
    : "${MEMORYHUB_DB_PASSWORD:?Set MEMORYHUB_DB_PASSWORD for external mode}"
    : "${MEMORYHUB_DB_NAME:?Set MEMORYHUB_DB_NAME for external mode}"
    : "${MEMORYHUB_MIGRATION_DB_ADMIN_URL:?Set MEMORYHUB_MIGRATION_DB_ADMIN_URL to an admin URL for the isolated test PostgreSQL server}"
    : "${MEMORYHUB_VALKEY_URL:?Set MEMORYHUB_VALKEY_URL for external mode}"
    : "${MEMORYHUB_S3_ENDPOINT:?Set MEMORYHUB_S3_ENDPOINT for external mode}"
    : "${MEMORYHUB_S3_ACCESS_KEY:?Set MEMORYHUB_S3_ACCESS_KEY for external mode}"
    : "${MEMORYHUB_S3_SECRET_KEY:?Set MEMORYHUB_S3_SECRET_KEY for external mode}"
    : "${MEMORYHUB_S3_SECURE:?Set MEMORYHUB_S3_SECURE for external mode}"
    echo "Using externally managed integration services."
    ;;
  *)
    echo "Unsupported MEMORYHUB_INTEGRATION_INFRA='$INTEGRATION_INFRA'; use 'compose' or 'external'." >&2
    exit 2
    ;;
esac

start_auth_and_mcp() {
  export AUTH_DB_HOST="$MEMORYHUB_DB_HOST"
  export AUTH_DB_PORT="$MEMORYHUB_DB_PORT"
  export AUTH_DB_USER="$MEMORYHUB_DB_USER"
  export AUTH_DB_PASSWORD="$MEMORYHUB_DB_PASSWORD"
  export AUTH_DB_NAME="$MEMORYHUB_DB_NAME"
  export AUTH_HOST=127.0.0.1
  export AUTH_PORT=8081
  export AUTH_ISSUER=http://127.0.0.1:8081
  export AUTH_AUDIENCE=memoryhub
  export AUTH_ADMIN_KEY="$("$PYTHON_BIN" -c 'import secrets; print(secrets.token_urlsafe(32))')"
  export AUTH_INTERNAL_SERVICE_KEY="$("$PYTHON_BIN" -c 'import secrets; print(secrets.token_urlsafe(32))')"
  export MEMORYHUB_TEST_AUTH_URL=http://127.0.0.1:8081
  export MEMORYHUB_TEST_MCP_URL=http://127.0.0.1:8080/mcp/

  SERVICE_TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/memoryhub-integration-services.XXXXXX")"
  export AUTH_KEYS_DIR="$SERVICE_TMP_DIR/auth-keys"

  echo "Applying core and auth schemas to the isolated integration database..."
  "$PYTHON_BIN" -m alembic upgrade head
  (
    cd "$REPO_ROOT/memoryhub-auth"
    exec "$PYTHON_BIN" -m alembic upgrade head
  )

  echo "Starting the auth service and MCP server..."
  (
    cd "$REPO_ROOT/memoryhub-auth"
    exec "$PYTHON_BIN" -m uvicorn src.main:app --host 127.0.0.1 --port 8081
  ) >"$SERVICE_TMP_DIR/auth.log" 2>&1 &
  AUTH_PID=$!

  export AUTH_JWKS_URI=http://127.0.0.1:8081/.well-known/jwks.json
  export AUTH_API_KEY_VALIDATE_URL=http://127.0.0.1:8081/internal/validate-api-key
  export MCP_TRANSPORT=http
  export MCP_HTTP_HOST=127.0.0.1
  export MCP_HTTP_PORT=8080
  export MCP_HTTP_PATH=/mcp/
  export MEMORYHUB_TOOL_PROFILE=minimal
  export MEMORYHUB_USERS_JSON='{"users": []}'
  export MEMORYHUB_EMBEDDING_URL=
  export MEMORYHUB_RERANKER_URL=
  (
    cd "$REPO_ROOT/memory-hub-mcp"
    exec "$PYTHON_BIN" -m src.main
  ) >"$SERVICE_TMP_DIR/mcp.log" 2>&1 &
  MCP_PID=$!

  echo "Waiting for auth service and MCP server readiness..."
  for attempt in {1..60}; do
    if curl --fail --silent http://127.0.0.1:8081/healthz >/dev/null; then
      break
    fi
    if ! kill -0 "$AUTH_PID" 2>/dev/null; then
      echo "The auth service stopped during startup:" >&2
      tail -n 80 "$SERVICE_TMP_DIR/auth.log" >&2
      return 1
    fi
    if (( attempt == 60 )); then
      echo "The auth service did not become ready:" >&2
      tail -n 80 "$SERVICE_TMP_DIR/auth.log" >&2
      return 1
    fi
    sleep 1
  done

  for attempt in {1..60}; do
    status="$(curl --silent --output /dev/null --write-out '%{http_code}' "$MEMORYHUB_TEST_MCP_URL" || true)"
    if [[ "$status" =~ ^[1-4][0-9][0-9]$ ]]; then
      return 0
    fi
    if ! kill -0 "$MCP_PID" 2>/dev/null; then
      echo "The MCP server stopped during startup:" >&2
      tail -n 80 "$SERVICE_TMP_DIR/mcp.log" >&2
      return 1
    fi
    if (( attempt == 60 )); then
      echo "The MCP server did not become ready:" >&2
      tail -n 80 "$SERVICE_TMP_DIR/mcp.log" >&2
      return 1
    fi
    sleep 1
  done
}

start_auth_and_mcp

echo "Running integration tests..."
if [[ -x "$VENV/bin/pytest" ]]; then
  "$VENV/bin/pytest" tests/integration/ -v --tb=short
else
  "$PYTHON_BIN" -m pytest tests/integration/ -v --tb=short
fi
