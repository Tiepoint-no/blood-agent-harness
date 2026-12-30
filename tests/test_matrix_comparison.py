import json
import runpy
from pathlib import Path

import pytest

compare = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/compare_matrix.py"))[
    "compare"
]


def test_recount_and_refuse_comparison_drift(tmp_path):
    task = {"task_id": "task", "language": "blood", "category": "event"}
    tasks = {"task": task}
    paths = []
    for model in ["left", "right"]:
        path = tmp_path / model
        path.mkdir()
        common = dict(model=model, blood_version="0.0.26", pack_sha256="a" * 64)
        summary = dict(
            **common,
            cell="raw_t1",
            max_turns=1,
            tier="raw",
            language="all",
            summary={
                "total_tasks": 1,
                "pass_at_1": 1,
                "pass_at_k": 1,
                "by_language": {"blood": {"pass_at_1": 1, "pass_at_k": 1, "tasks": 1}},
                "bucket_counts": {"none": 1},
            },
        )
        (path / "raw_t1.summary.json").write_text(json.dumps(summary))
        row = dict(**common, task_id="task", turn=1, passed=True, failure_bucket="none")
        (path / "raw_t1.trajectories.jsonl").write_text(json.dumps(row) + "\n")
        paths.append(path)
    assert [r["passed"] for r in compare(tasks, paths, "raw_t1")] == [1, 1]
    result = paths[1] / "raw_t1.trajectories.jsonl"
    original = result.read_text()
    for bad in ["", original + original, original.replace("true", "false")]:
        result.write_text(bad)
        with pytest.raises(ValueError):
            compare(tasks, paths, "raw_t1")
    result.write_text(original.replace("a" * 64, "b" * 64))
    metadata = paths[1] / "raw_t1.summary.json"
    metadata.write_text(metadata.read_text().replace("a" * 64, "b" * 64))
    with pytest.raises(ValueError):
        compare(tasks, paths, "raw_t1")
