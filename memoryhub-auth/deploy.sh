#!/bin/bash
# Deployment script for MemoryHub Auth Service to OpenShift
# Usage: ./deploy.sh [project-name]
#
# Conforms to docs/build-deploy-hardening.md (#88).

set -euo pipefail

PROJECT="${1:-memoryhub-auth}"
CONTEXT="${MEMORYHUB_CONTEXT:-$(oc config current-context 2>/dev/null)}"
# One switch for the whole chain (docs/ui/human-access.md, "Rollback"):
# openshift-rbac -> AUTH_ENTITLEMENT_MODE=openshift-rbac; lists -> off.
UI_NAMESPACE="${MEMORYHUB_UI_NAMESPACE:-memoryhub-ui}"
case "${MEMORYHUB_UI_ROLE_SOURCE:-openshift-rbac}" in
    openshift-rbac) ENTITLEMENT_MODE="openshift-rbac" ;;
    lists) ENTITLEMENT_MODE="off" ;;
    *) echo "Error: MEMORYHUB_UI_ROLE_SOURCE must be openshift-rbac or lists"; exit 1 ;;
esac

# Manifest is rewritten through sed to embed cluster-specific URLs.
# The image reference stays as the short imagestream tag (auth-server:latest)
# so the resolve-names annotation can rewrite it to a pinned digest at
# apply time.  Rewriting to the full registry path defeats the annotation
# and causes #88 digest mismatches.
apply_manifest() {
    # The dashboard namespace holds the Roles that decide who may use
    # MemoryHub (docs/auth/human-role-resolution.md).
    sed "s|__AUTH_ISSUER__|${AUTH_ISSUER_URL}|g; \
         s|__OAUTH_AUTHORIZE_URL__|${OAUTH_AUTHORIZE_URL}|g; \
         s|__ENTITLEMENT_NAMESPACE__|${UI_NAMESPACE}|g; \
         s|__ENTITLEMENT_MODE__|${ENTITLEMENT_MODE}|g" openshift.yaml | \
        oc apply --context "$CONTEXT" -f - -n "$PROJECT"
}

# RBAC must exist before the checks are switched on: without the dashboard
# Roles nobody would be entitled, and every sign-in would be refused.
if [ "$ENTITLEMENT_MODE" = "openshift-rbac" ] && \
   ! oc get role memoryhub-dashboard-user -n "$UI_NAMESPACE" --context "$CONTEXT" &>/dev/null; then
    echo "Error: dashboard Roles are missing in $UI_NAMESPACE; entitlement checks would refuse everyone."
    echo "  Run: memoryhub-ui/deploy/dashboard-access.sh --context $CONTEXT --namespace $UI_NAMESPACE bootstrap"
    echo "  (scripts/deploy-full.sh does this before deploying auth)"
    exit 1
fi

echo "========================================="
echo "MemoryHub Auth — Deployment to OpenShift"
echo "========================================="
echo "Project: $PROJECT"
echo ""

# Check if logged in to OpenShift
if ! oc whoami --context "$CONTEXT" &>/dev/null; then
    echo "Error: Not logged in to OpenShift. Please run 'oc login' first."
    exit 1
fi

# Derive cluster-specific URLs (used by apply_manifest via sed)
echo "→ Resolving cluster URLs..."
OAUTH_HOST=$(oc get route --context "$CONTEXT" oauth-openshift -n openshift-authentication -o jsonpath='{.spec.host}' 2>/dev/null || true)
if [ -n "$OAUTH_HOST" ]; then
    OAUTH_AUTHORIZE_URL="https://${OAUTH_HOST}/oauth/authorize"
else
    echo "  No oauth-openshift route (ROSA cluster?) — querying API metadata..."
    OAUTH_AUTHORIZE_URL=$(oc get --context "$CONTEXT" --raw '/.well-known/oauth-authorization-server' \
        | python3 -c "import sys,json; print(json.load(sys.stdin).get('authorization_endpoint',''))" \
        || true)
    if [ -z "$OAUTH_AUTHORIZE_URL" ]; then
        echo "Error: Cannot resolve OpenShift OAuth endpoint via route or API metadata."
        exit 1
    fi
fi
echo "  OAuth authorize: $OAUTH_AUTHORIZE_URL"
# Resolve the apps domain for constructing redirect URIs
APPS_DOMAIN=$(oc get ingress.config.openshift.io cluster --context "$CONTEXT" -o jsonpath='{.spec.domain}' 2>/dev/null || echo "")
# AUTH_ISSUER_URL — try to resolve now (Route may already exist from a
# previous deploy).  If not, it's resolved after the first apply creates
# the Route, and the re-apply after the build embeds the real value.
ROUTE_HOST=$(oc get route --context "$CONTEXT" auth-server -n "$PROJECT" -o jsonpath='{.spec.host}' 2>/dev/null || echo "")
if [ -n "$ROUTE_HOST" ]; then
    AUTH_ISSUER_URL="https://${ROUTE_HOST}"
else
    AUTH_ISSUER_URL="__AUTH_ISSUER__"
fi

# Create project if it doesn't exist
echo "→ Setting up project..."
if oc get namespace --context "$CONTEXT" "$PROJECT" &>/dev/null; then
    echo "  Using existing project: $PROJECT"
else
    echo "  Creating new project: $PROJECT"
    oc create namespace --context "$CONTEXT" "$PROJECT"
fi

# Generate RSA keys for JWT signing if the secret doesn't exist or has empty values
echo "→ Checking RSA key secret..."
EXISTING_KEY=$(oc get secret --context "$CONTEXT" auth-rsa-keys -n "$PROJECT" -o jsonpath='{.data.AUTH_RSA_PRIVATE_KEY_PEM}' 2>/dev/null || echo "")
if [ -z "$EXISTING_KEY" ] || [ "$EXISTING_KEY" = "" ]; then
    echo "  Generating RSA-2048 key pair for JWT signing..."
    TMPKEYS=$(mktemp -d)
    trap "rm -rf $TMPKEYS" EXIT
    openssl genrsa 2048 > "$TMPKEYS/private.pem" 2>/dev/null
    openssl rsa -in "$TMPKEYS/private.pem" -pubout > "$TMPKEYS/public.pem" 2>/dev/null

    # Create/replace the secret with real keys
    oc create secret generic auth-rsa-keys \
        --from-file=AUTH_RSA_PRIVATE_KEY_PEM="$TMPKEYS/private.pem" \
        --from-file=AUTH_RSA_PUBLIC_KEY_PEM="$TMPKEYS/public.pem" \
        --dry-run=client -o yaml | oc apply --context "$CONTEXT" -f - -n "$PROJECT"
    echo "  RSA key secret created."
else
    echo "  RSA key secret already exists."
fi

# Generate OpenShift OAuth client secret if it doesn't exist
echo "→ Checking OpenShift OAuth client secret..."
EXISTING_OAUTH_SECRET=$(oc get secret --context "$CONTEXT" openshift-oauth-client-secret -n "$PROJECT" -o jsonpath='{.data.AUTH_OPENSHIFT_OAUTH_CLIENT_SECRET}' 2>/dev/null || echo "")
if [ -z "$EXISTING_OAUTH_SECRET" ]; then
    echo "  Generating OpenShift OAuth client secret..."
    OAUTH_SECRET=$(openssl rand -base64 32 | tr -d '\n')
    oc create secret generic openshift-oauth-client-secret \
        --from-literal=AUTH_OPENSHIFT_OAUTH_CLIENT_SECRET="$OAUTH_SECRET" \
        --dry-run=client -o yaml | oc apply --context "$CONTEXT" -f - -n "$PROJECT"
    echo "  OpenShift OAuth client secret created."
else
    echo "  OpenShift OAuth client secret already exists."
fi

# Generate internal service key for MCP→auth API key validation
echo "→ Checking internal service key..."
if oc get secret --context "$CONTEXT" auth-internal-service-key -n "$PROJECT" &>/dev/null; then
    echo "  Internal service key already exists."
else
    echo "  Generating internal service key..."
    oc create secret generic auth-internal-service-key \
        --from-literal=AUTH_INTERNAL_SERVICE_KEY="$(openssl rand -hex 32)" \
        --context "$CONTEXT" -n "$PROJECT"
    echo "  Internal service key created."
fi

# Apply OAuthClient CR (cluster-scoped, requires cluster-admin)
echo "→ Checking OAuthClient CR..."
if oc auth can-i --context "$CONTEXT" create oauthclients 2>/dev/null; then
    if [ -f deploy/oauthclient.yaml ]; then
        # Replace the placeholder secret with the actual value from the K8s Secret.
        OAUTH_SECRET_VALUE=$(oc get secret --context "$CONTEXT" openshift-oauth-client-secret -n "$PROJECT" \
            -o jsonpath='{.data.AUTH_OPENSHIFT_OAUTH_CLIENT_SECRET}' | base64 -d)
        # Resolve redirect URI for OAuthClient
        if [ "$AUTH_ISSUER_URL" != "__AUTH_ISSUER__" ]; then
            REDIRECT_URI="${AUTH_ISSUER_URL}/oauth/openshift/callback"
        else
            REDIRECT_URI="https://auth-server-${PROJECT}.${APPS_DOMAIN}/oauth/openshift/callback"
        fi
        sed "s|secret: PLACEHOLDER-SEE-COMMENTS-ABOVE|secret: $OAUTH_SECRET_VALUE|; s|__REDIRECT_URI__|$REDIRECT_URI|" \
            deploy/oauthclient.yaml | oc apply --context "$CONTEXT" -f - 2>&1
        echo "  OAuthClient CR applied."
    else
        echo "  deploy/oauthclient.yaml not found, skipping."
    fi
else
    echo "  Skipping OAuthClient CR (no cluster-admin permissions)."
    echo "  Ask a cluster-admin to run: oc apply -f deploy/oauthclient.yaml"
fi

# Cluster-scoped RBAC (for token exchange / TokenReview)
echo "→ Checking RBAC for token exchange..."
if oc auth can-i create clusterrolebindings --context "$CONTEXT" 2>/dev/null; then
    echo "  ClusterRoleBindings will be applied with the manifest."
else
    echo "  Warning: No permission to create ClusterRoleBindings."
    echo "  Token exchange requires cluster-scoped RBAC."
    echo "  Ask a cluster-admin to run:"
    echo "    oc apply -f openshift.yaml  (for ServiceAccount, ClusterRole, ClusterRoleBindings)"
fi

# Run Alembic migrations before deploying new code
echo "→ Running database migrations..."
DB_NAMESPACE="memoryhub-db"
oc port-forward --context "$CONTEXT" -n "$DB_NAMESPACE" svc/memoryhub-pg 15432:5432 &
MIGRATE_PF_PID=$!
WAITED=0
until nc -z localhost 15432 2>/dev/null; do
    if [ $WAITED -ge 10 ]; then
        echo "  ERROR: Port-forward for migrations did not become ready."
        kill "$MIGRATE_PF_PID" 2>/dev/null || true
        exit 1
    fi
    sleep 1
    WAITED=$((WAITED + 1))
done
DB_PASS=$(oc get secret --context "$CONTEXT" memoryhub-pg-credentials -n "$DB_NAMESPACE" \
    -o jsonpath='{.data.POSTGRES_PASSWORD}' | base64 -d)
AUTH_DB_HOST=localhost \
AUTH_DB_PORT=15432 \
AUTH_DB_USER=memoryhub \
AUTH_DB_PASSWORD="$DB_PASS" \
AUTH_DB_NAME=memoryhub \
    .venv/bin/alembic upgrade head 2>&1
kill "$MIGRATE_PF_PID" 2>/dev/null || true
echo "  Migrations complete."

# Apply OpenShift resources (skip the RSA secret since we handle it above)
echo "→ Applying OpenShift resources..."
apply_manifest


# Build
echo "→ Building container image..."
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUILD_DIR=$(mktemp -d)
trap "rm -rf $BUILD_DIR" EXIT

cp Containerfile requirements.txt alembic.ini "$BUILD_DIR/"
cp -R alembic "$BUILD_DIR/"
cp conftest.py "$BUILD_DIR/" 2>/dev/null || true
rsync -a --exclude='__pycache__' --exclude='*.pyc' --exclude='*.pyo' --exclude='.mypy_cache' src/ "$BUILD_DIR/src/"
mkdir -p "$BUILD_DIR/memoryhub_core"
cp "$SCRIPT_DIR/../src/memoryhub_core/__init__.py" "$BUILD_DIR/memoryhub_core/"
cp "$SCRIPT_DIR/../src/memoryhub_core/policy.py" "$BUILD_DIR/memoryhub_core/"

# Fix permissions
FIXED_COUNT=$(find "$BUILD_DIR" -name "*.py" -perm 600 2>/dev/null | wc -l | tr -d ' ')
if [ "$FIXED_COUNT" -gt "0" ]; then
    echo "  Fixing $FIXED_COUNT file(s) with 600 permissions..."
    find "$BUILD_DIR" -name "*.py" -perm 600 -exec chmod 644 {} \;
fi

oc start-build --context "$CONTEXT" auth-server --from-dir="$BUILD_DIR" --follow -n "$PROJECT"

ROUTE_HOST=$(oc get route --context "$CONTEXT" auth-server -n "$PROJECT" -o jsonpath='{.spec.host}' 2>/dev/null || echo "")
if [ -n "$ROUTE_HOST" ]; then
    AUTH_ISSUER_URL="https://${ROUTE_HOST}"
    echo "  Auth issuer: $AUTH_ISSUER_URL"
else
    echo "Warning: Could not resolve auth-server Route — AUTH_ISSUER will be a placeholder"
    AUTH_ISSUER_URL="__AUTH_ISSUER__"
fi

# Re-apply manifest to re-resolve the :latest ImageStream tag against the
# selected image AND embed the issuer URL.  The Deployment
# carries `alpha.image.policy.openshift.io/resolve-names: '*'`, which
# rewrites the tag to a concrete digest at apply time and never re-resolves
# on its own.  Without this re-apply, the next rollout would spin up a pod
# on the digest currently selected by the ImageStream (#88, manifestation
# 3/4).
echo "→ Re-applying manifest to re-resolve image digest..."
apply_manifest

# Wait for rollout
echo "→ Deploying application..."
oc rollout restart --context "$CONTEXT" deployment/auth-server -n "$PROJECT" 2>/dev/null || true
oc rollout status --context "$CONTEXT" deployment/auth-server -n "$PROJECT" --timeout=300s

# Verify the running pod is on the just-pushed digest. This must come AFTER
# both rollouts complete (the initial restart and the env-triggered second
# rollout) so the final running spec is what we compare against. If the
# digests don't match, the build pushed but the Deployment is on an older
# digest -- exactly the failure family #88 closes.
echo "→ Verifying running digest matches imagestream :latest..."
RUNNING=$(oc get deploy --context "$CONTEXT" auth-server -n "$PROJECT" \
    -o jsonpath='{.spec.template.spec.containers[?(@.name=="auth-server")].image}' 2>/dev/null || echo "")
RUNNING_PUBLIC=$(oc get deploy --context "$CONTEXT" auth-server -n "$PROJECT" \
    -o jsonpath='{.spec.template.spec.containers[?(@.name=="auth-public")].image}' 2>/dev/null || echo "")
LATEST_DIGEST=$(oc get is --context "$CONTEXT" auth-server -n "$PROJECT" \
    -o jsonpath='{.status.tags[?(@.tag=="latest")].items[0].image}' 2>/dev/null || echo "")
echo "  Running: $RUNNING"
echo "  Public:  $RUNNING_PUBLIC"
echo "  Latest:  $LATEST_DIGEST"
if [ -z "$RUNNING" ] || [ -z "$RUNNING_PUBLIC" ] || [ -z "$LATEST_DIGEST" ]; then
    echo "ERROR: could not resolve running image or imagestream :latest digest"
    exit 1
fi
RUNNING_DIGEST="${RUNNING##*@}"
PUBLIC_DIGEST="${RUNNING_PUBLIC##*@}"
if [ "$RUNNING_DIGEST" != "$LATEST_DIGEST" ] || [ "$PUBLIC_DIGEST" != "$LATEST_DIGEST" ]; then
    echo "ERROR: running digest does not match imagestream :latest"
    echo "  This is the #88 failure family -- the build pushed but the"
    echo "  Deployment is on an older digest. Investigate before retrying."
    exit 1
fi
echo "  OK: running digest matches imagestream :latest"

echo ""
echo "========================================="
echo "Deployment Complete!"
echo "========================================="
if [ "$AUTH_ISSUER_URL" != "__AUTH_ISSUER__" ]; then
    echo "Auth Server URL: $AUTH_ISSUER_URL"
    echo ""
    echo "Test with:"
    echo "  curl -s ${AUTH_ISSUER_URL}/healthz"
    echo "  curl -s ${AUTH_ISSUER_URL}/.well-known/oauth-authorization-server | python3 -m json.tool"
    echo "  curl -s ${AUTH_ISSUER_URL}/.well-known/jwks.json | python3 -m json.tool"
else
    echo "Warning: Could not resolve auth-server Route URL"
fi
echo "========================================="
