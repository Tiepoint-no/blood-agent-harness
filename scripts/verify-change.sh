#!/bin/sh
# Run from a trusted harness checkout against a package in a Git worktree.
set -eu
# Refuse missing promisor objects, including on Git versions without lazy-fetch control.
export GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL=""
if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
    echo "usage: $0 PACKAGE_DIR BASE_COMMIT [PACK_DIR]" >&2
    exit 2
fi
package=$1
base=$(git -C "$package" rev-parse --verify --end-of-options "$2^{commit}") || exit 2
baseline=$(mktemp)
trap 'rm -f "$baseline"' EXIT
git -C "$package" show "$base:./package.blood" > "$baseline" || exit 2
if [ "$#" -eq 3 ]; then
    set -- --pack "$3"
else
    set -- --packs-dir packs
fi
if [ -n "${BLOOD_TOOLCHAINS:-}" ]; then
    if [ -n "${BLOOD_BIN:-}" ]; then
        echo "Choose either BLOOD_BIN or BLOOD_TOOLCHAINS" >&2
        exit 2
    fi
    set -- "$@" --toolchains-dir "$BLOOD_TOOLCHAINS"
else
    set -- "$@" --blood-bin "${BLOOD_BIN:-blood}"
fi
python3 -m blood_agent_harness.cli verify --workspace "$package" \
    --baseline-package "$baseline" --strict-toolchain "$@"
