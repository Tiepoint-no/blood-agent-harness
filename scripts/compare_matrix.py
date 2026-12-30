"""Recount a completed cell from individual trials, including legacy JSONL reports."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from blood_agent_harness import load_tasks
from blood_agent_harness.matrix import CELLS, LIMIT_MESSAGE


def recount(tasks, directory, cell):
    tier, turns, language = CELLS[cell]
    meta = json.loads((directory / f"{cell}.summary.json").read_text(encoding="utf-8"))
    expected = {k for k, t in tasks.items() if language == "all" or t["language"] == language}
    if not expected or (meta["cell"], meta["max_turns"], meta["tier"], meta["language"]) != (
        cell,
        turns,
        tier,
        language,
    ):
        raise ValueError(f"{directory}: wrong cell")
    trials = defaultdict(list)
    with (directory / f"{cell}.trajectories.jsonl").open(encoding="utf-8") as source:
        for line in source:
            row = json.loads(line)
            if any(row[k] != meta[k] for k in ("model", "blood_version", "pack_sha256")):
                raise ValueError(f"{directory}: mixed inputs")
            trials[row["task_id"]].append(row)
    if set(trials) != expected:
        raise ValueError(f"{directory}: incomplete or mismatched task set")
    counts = defaultdict(lambda: dict(tasks=0, pass_at_1=0, pass_at_k=0))
    buckets = Counter()
    limits = 0
    for name, rows in trials.items():
        last = rows[-1]
        limited = last["failure_bucket"] == "format_or_protocol" and any(
            d["code"] == "PROTOCOL_MALFORMED_RESPONSE" and d["message"] == LIMIT_MESSAGE
            for d in last.get("diagnostics", [])
        )
        limits += int(limited)
        if (
            [r["turn"] for r in rows] != list(range(1, len(rows) + 1))
            or len(rows) > turns
            or any(r["passed"] for r in rows[:-1])
            or any(r["passed"] is not (r["failure_bucket"] == "none") for r in rows)
            or (
                len(rows) < turns
                and not last["passed"]
                and not limited
                and last["failure_bucket"] != "timeout_or_transport"
            )
        ):
            raise ValueError(f"{directory}: invalid turn history for {name}")
        counts[tasks[name]["language"]]["tasks"] += 1
        counts[tasks[name]["language"]]["pass_at_1"] += int(rows[0]["passed"])
        counts[tasks[name]["language"]]["pass_at_k"] += int(last["passed"])
        buckets[last["failure_bucket"]] += 1
    score = meta["summary"]
    if (
        score["total_tasks"] != len(expected)
        or score["pass_at_1"] != sum(c["pass_at_1"] for c in counts.values())
        or score["pass_at_k"] != buckets["none"]
        or meta.get("output_limited", 0) != limits
        or score["by_language"] != counts
        or Counter(score["bucket_counts"]) != buckets
    ):
        raise ValueError(f"{directory}: summary disagrees with trajectories")
    return dict(
        model=meta["model"],
        blood_version=meta["blood_version"],
        pack_sha256=meta["pack_sha256"],
        cell=cell,
        tasks=len(expected),
        passed=buckets["none"],
        output_limited=limits,
        transport=buckets["timeout_or_transport"],
        by_language=dict(counts),
    )


def compare(tasks, directories, cell):
    rows = [recount(tasks, path, cell) for path in directories]
    if len({(r["blood_version"], r["pack_sha256"]) for r in rows}) != 1:
        raise ValueError("Different compiler or skill pack")
    if len({r["model"] for r in rows}) != len(rows):
        raise ValueError("Duplicate model")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks-dir", type=Path, required=True)
    parser.add_argument("--cell", choices=CELLS, required=True)
    parser.add_argument("directories", type=Path, nargs="+")
    args = parser.parse_args()
    tasks = {t.task_id: t.to_dict() for t in load_tasks(args.tasks_dir)}
    print(json.dumps(compare(tasks, args.directories, args.cell), indent=2))
