#!/bin/sh
# Run from a trusted harness checkout against a package in a Git worktree.
set -eu
if [ "$#" -ne 3 ]; then
    echo "usage: $0 PACKAGE_DIR BASE_COMMIT PACK_DIR" >&2
    exit 2
fi
package=$1
base=$(git -C "$package" rev-parse --verify --end-of-options "$2^{commit}") || exit 2
baseline=$(mktemp)
trap 'rm -f "$baseline"' EXIT
git -C "$package" show "$base:./package.blood" > "$baseline" || exit 2
python3 -m blood_agent_harness.cli verify --workspace "$package" \
    --baseline-package "$baseline" --strict-toolchain --pack "$3" \
    --blood-bin "${BLOOD_BIN:-blood}"
