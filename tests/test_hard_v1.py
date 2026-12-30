"""The harder slice stays reproducible and can be joined to the original 30 tasks."""

import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

from blood_agent_harness import load_tasks

ROOT = Path(__file__).resolve().parents[1]


def test_hard_v1_is_reproducible_and_disjoint(tmp_path: Path) -> None:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ("build_suite_v1.py", "build_hard_v1.py"):
        shutil.copyfile(ROOT / "scripts" / name, scripts / name)
    subprocess.run([sys.executable, str(scripts / "build_hard_v1.py")], check=True)

    def contents(root: Path) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in (root / "benchmarks/hard_v1").glob("*.json")}

    assert contents(tmp_path) == contents(ROOT)
    tasks = load_tasks(ROOT / "benchmarks/hard_v1")
    assert Counter(t.category for t in tasks) == {
        "E_event_streams": 4,
        "F_text_parsing": 4,
        "G_algorithms": 4,
    }
    original = load_tasks(ROOT / "benchmarks/suite_v1", language="blood")
    assert len({t.task_id for t in (*original, *tasks)}) == 42


def test_hard_v1_public_contracts_and_protected_cases() -> None:
    for t in load_tasks(ROOT / "benchmarks/hard_v1"):
        assert t.language == "blood" and t.blood_version == "0.0.26"
        assert not t.requires_native and not t.requires_verify and not t.allowed_caps
        assert t.editable_files == ("solution.blood",)
        assert set(t.reference_files) == set(t.editable_files)
        assert set(t.protected_files) == {"package.blood", "cases.blood"}
        assert "caps: []" in t.baseline_files["package.blood"]
        tests = t.baseline_files["cases.blood"]
        assert tests.count("assert (try ") >= 8
        assert tests.count(".Ok(") >= 3
        assert tests.count(".Err(") >= 2
        reasons = set(re.findall(r'reason: "(\w+)"', t.reference_files["solution.blood"]))
        assert reasons == set(re.findall(r'reason: "(\w+)"', tests)), t.task_id
        for reason in reasons:
            assert f'"{reason}"' in t.prompt, t.task_id
