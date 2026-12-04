#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$SCRIPT_DIR/../verified-openshift-build.sh"

oc() {
    case "$1" in
        start-build) echo 'build.build.openshift.io/example-1' ;;
        logs) return 0 ;;
        get) echo "$TEST_BUILD_PHASE" ;;
        *) return 1 ;;
    esac
}

TEST_BUILD_PHASE=Complete
start_verified_build test-context test-namespace example /tmp

for TEST_BUILD_PHASE in Failed Error Cancelled; do
    if start_verified_build test-context test-namespace example /tmp; then
        echo "Build phase $TEST_BUILD_PHASE was accepted." >&2
        exit 1
    fi
done

echo 'OpenShift build phase checks passed.'
