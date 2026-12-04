#!/usr/bin/env bash
# Start a binary OpenShift build and verify its terminal phase.

start_verified_build() {
    local context="$1" namespace="$2" config="$3" build_dir="$4"
    local build phase attempt

    build=$(oc start-build --context "$context" "$config" \
        --from-dir="$build_dir" -n "$namespace" -o name) || return 1
    if [[ "$build" != */* ]]; then
        echo "Could not determine the OpenShift build resource: $build" >&2
        return 1
    fi

    # Log streaming is best effort; the build phase is the source of truth.
    oc logs --context "$context" -n "$namespace" --follow "$build" || \
        echo "Build log stream ended; checking final build phase." >&2

    for ((attempt = 0; attempt < 360; attempt++)); do
        phase=$(oc get --context "$context" -n "$namespace" "$build" \
            -o jsonpath='{.status.phase}') || return 1
        case "$phase" in
            Complete)
                echo "OpenShift build $build completed."
                return 0
                ;;
            Failed|Error|Cancelled)
                echo "OpenShift build $build ended in phase $phase." >&2
                return 1
                ;;
        esac
        sleep 5
    done
    echo "Timed out waiting for OpenShift build $build (last phase: $phase)." >&2
    return 1
}
