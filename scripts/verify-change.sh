#!/bin/sh
# Run from a trusted harness checkout against a package in a Git worktree.
set -eu
head=
baseline=--git-base
staged=no
if [ "${1:-}" = --staged ]; then
    staged=yes
    shift
elif [ "${1:-}" = --branch ]; then
    baseline=--git-target
    shift
elif [ "${1:-}" = --git-head ]; then
    head=${2:-}
    if [ -z "$head" ]; then
        echo "--git-head requires a commit" >&2
        exit 2
    fi
    shift 2
fi
native=no
if [ "${1:-}" = --native ]; then
    native=yes
    shift
fi
summary=no
if [ "${1:-}" = --summary ]; then
    summary=yes
    shift
fi
if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
    echo "usage: $0 [--staged | --branch | --git-head REV] [--native] [--summary] PACKAGE_DIR BASE_OR_TARGET [PACK_DIR]" >&2
    exit 2
fi
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
package=$1
base=$2
if [ "$#" -eq 3 ]; then
    set -- --pack "$3"
else
    set -- --packs-dir "$root/packs"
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
if [ -n "${BLOOD_MIN_VM_TESTS:-}" ]; then
    set -- "$@" --min-vm-tests "$BLOOD_MIN_VM_TESTS"
fi
if [ "$staged" = yes ]; then
    set -- "$@" --staged
elif [ -n "$head" ]; then
    set -- "$@" --git-head "$head"
fi
if [ "$native" = yes ]; then
    set -- "$@" --native
fi
if [ -n "${BLOOD_MIN_NATIVE_TESTS:-}" ]; then
    set -- "$@" --min-native-tests "$BLOOD_MIN_NATIVE_TESTS"
fi
if [ "$summary" = yes ]; then
    set -- "$@" --summary
fi
PYTHONPATH="$root" python3 -B -P -m blood_agent_harness.cli verify --workspace "$package" \
    "$baseline" "$base" "$@"
