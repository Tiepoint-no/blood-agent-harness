"""Run a trusted project check for changed package trees in outgoing branches."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Iterable


def branch_tips(records: Iterable[str]) -> list[str]:
    tips = {}
    for record in records:
        # Only the last three ASCII spaces delimit fixed fields. Git may
        # preserve a source expression with spaces, or Unicode in a ref.
        fields = record.removesuffix("\n").rsplit(" ", 3)
        if len(fields) != 4 or not all(fields):
            raise ValueError("invalid Git pre-push record")
        _, oid, destination, remote_oid = fields
        if not all(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", s) for s in (oid, remote_oid)):
            raise ValueError("invalid Git pre-push object ID")
        if destination.startswith("refs/heads/") and oid.strip("0"):
            tips[oid] = None
    return list(tips)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", default="refs/remotes/origin/main")
    parser.add_argument("--path", action="append", required=True, dest="paths")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.command[:1] != ["--"] or len(args.command) < 2:
        parser.error("supply -- COMMAND to receive the head and base commits")

    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")

    def git(*cmd: str) -> str:
        return subprocess.check_output(["git", *cmd], text=True, env=env).strip()

    try:
        tips = branch_tips(sys.stdin)
        if not tips:
            return 0
        if git("rev-parse", "--is-shallow-repository") != "false":
            raise ValueError("cannot determine a reliable base in a shallow clone")
        target = git("rev-parse", "--verify", "--end-of-options", args.target + "^{commit}")
        for tip in tips:
            head = git("rev-parse", "--verify", "--end-of-options", tip + "^{commit}")
            bases = git("merge-base", "--all", target, head).splitlines()
            if len(bases) != 1:
                raise ValueError("expected one merge base")
            base = bases[0]
            diff = subprocess.run(
                ["git", "--literal-pathspecs", "diff", "--quiet", "--no-ext-diff",
                 "--no-renames", base, head, "--", *args.paths],
                env=env,
            )
            if diff.returncode == 0:
                continue
            if diff.returncode != 1:
                raise ValueError("could not compare outgoing package paths")
            result = subprocess.run(
                [*args.command[1:], head, base], stdin=subprocess.DEVNULL, env=env
            )
            if result.returncode:
                return result.returncode if result.returncode > 0 else 1
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Blood pre-push check stopped: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
