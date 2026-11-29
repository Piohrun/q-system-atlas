#!/usr/bin/env bash
# Run on the agent with a pre-provisioned Atlas and an existing application checkout.
set -euo pipefail

die() { printf 'Atlas CI: %s\n' "$*" >&2; exit 1; }
workspace_path() {
    if [[ $1 = /* ]]; then printf '%s\n' "$1"; else printf '%s/%s\n' "$WORKSPACE" "$1"; fi
}
[[ ${WORKSPACE:-} = /* && -d $WORKSPACE ]] || die "WORKSPACE must name an existing absolute directory."
[[ ${BUILD_NUMBER:-} =~ ^[0-9]+$ ]] || die "BUILD_NUMBER must be numeric."

case ${1:-} in
collect)
    [[ ${ATLAS_HOME:-} = /* && -x $ATLAS_HOME/qatlas ]] || die "ATLAS_HOME must contain the installed qatlas executable."
    [[ -n ${ATLAS_BASE:-} ]] || die "Set ATLAS_BASE to a locally available base commit or ref."
    cd -- "$ATLAS_HOME"
    bundle=$(mktemp -d -- "$WORKSPACE/atlas-review-$BUILD_NUMBER.XXXXXXXX")
    junit_copy=
    cleanup() {
        rm -rf -- "$bundle"
        if [[ -n $junit_copy ]]; then rm -f -- "$junit_copy"; fi
    }
    trap cleanup EXIT
    args=(bundle "--repo=$WORKSPACE" "--base=$ATLAS_BASE" "--head=${ATLAS_HEAD:-HEAD}" "--out=$bundle")
    if [[ -n ${ATLAS_EVIDENCE_MANIFEST:-} ]]; then
        args+=("--evidence-manifest=$(workspace_path "$ATLAS_EVIDENCE_MANIFEST")")
    fi
    for side in base head; do
        prefix=ATLAS_${side^^}
        results_var=${prefix}_RESULTS
        junit_var=${prefix}_JUNIT
        state_var=${prefix}_STATE
        trace_var=${prefix}_TRACE
        mutation_var=${prefix}_MUTATION
        results=${!results_var:-}
        junit=${!junit_var:-}
        if [[ -n $results && -n $junit ]]; then
            die "Choose either $results_var or $junit_var for this revision."
        fi
        if [[ -n $results ]]; then
            results=$(workspace_path "$results")
            args+=("--$side-report=$results/test-results.json")
            if [[ -e $results/coverage.json ]]; then args+=("--$side-coverage=$results/coverage.json"); fi
        elif [[ -n $junit ]]; then
            junit=$(workspace_path "$junit")
            if [[ $side == head ]]; then
                junit_copy=$(mktemp -- "$WORKSPACE/.atlas-junit-$BUILD_NUMBER.XXXXXXXX")
                cp -- "$junit" "$junit_copy"
                junit=$junit_copy
            fi
            args+=("--$side-junit=$junit")
        fi
        if [[ -n ${!mutation_var:-} ]]; then args+=("--$side-mutation=$(workspace_path "${!mutation_var}")"); fi
        if [[ -n ${!state_var:-} ]]; then args+=("--$side-state=$(workspace_path "${!state_var}")"); fi
        if [[ -n ${!trace_var:-} ]]; then args+=("--$side-trace=$(workspace_path "${!trace_var}")"); fi
    done
    "$ATLAS_HOME/qatlas" "${args[@]}" >/dev/null
    if [[ -n $junit_copy ]]; then mv -- "$junit_copy" "$bundle/junit.xml"; fi
    trap - EXIT
    printf '%s\n' "${bundle##*/}"
    ;;
check-head)
    [[ ${ATLAS_REVIEW_DIR:-} =~ ^atlas-review-[0-9]+\.[a-zA-Z0-9]+$ &&
       $ATLAS_REVIEW_DIR == "atlas-review-$BUILD_NUMBER."* ]] || die "Set ATLAS_REVIEW_DIR to this build's collect output."
    python3 -I - "$WORKSPACE/$ATLAS_REVIEW_DIR/data/review.json" "${ATLAS_HEAD_EXIT:-0}" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as stream:
    report = json.load(stream)
status = sys.argv[2]
if not status.isascii() or not status.isdecimal() or not 0 <= int(status) <= 255:
    sys.exit("ATLAS_HEAD_EXIT must be the test runner's numeric exit status (0 through 255).")
head = report["evidence"]["head"]
failed = False
if head is None:
    print("No head test report supplied.")
else:
    if not head["tests"]:
        print("Head test report contains no executed or skipped cases.")
        failed = True
    for case in head["tests"]:
        if case["status"] in {"error", "fail"}:
            print(f'{case["status"]}: {case["label"]}')
            failed = True
    if "resQ reported an incomplete test run." in head["limitations"]:
        print("The head resQ run did not complete.")
        failed = True
if int(status):
    print(f"Head test runner exited with status {status}.")
    failed = True
sys.exit(1 if failed else 0)
PY
    ;;
*) die "Usage: review.sh collect | check-head" ;;
esac
