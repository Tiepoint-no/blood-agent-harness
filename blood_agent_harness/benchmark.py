"""Integrity-gated benchmark loader, baseline/reference gate, and 4-bucket scorer."""

from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .models import AttemptResult, BenchmarkTask
from .runner import BloodVerificationRunner, snapshot_file_hashes

_SAFE_TASK_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


@dataclass(frozen=True)
class TaskIntegrityResult:
    """Pre-flight proof: untouched baseline MUST fail and known reference MUST pass."""

    task_id: str
    baseline_failed: bool
    reference_passed: bool
    valid: bool
    baseline_stage: str
    reference_stage: str
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class BenchmarkSummary:
    """4-bucket scorecard summarizing pass@1, pass@k, and failure breakdown."""

    total_tasks: int
    pass_at_1: int
    pass_at_k: int
    pass_at_1_rate: float
    pass_at_k_rate: float
    mean_turns_on_pass: float
    bucket_counts: dict[str, int]
    by_category: dict[str, dict[str, Any]]
    by_language: dict[str, dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _require_str_list(raw: dict[str, Any], field: str, task_path: Path) -> tuple[str, ...]:
    val = raw.get(field, [])
    if not isinstance(val, list) or not all(isinstance(item, str) for item in val):
        raise ValueError(f"{task_path}: {field!r} must be a JSON list of strings")
    return tuple(val)


def load_task(task_path: Path) -> BenchmarkTask:
    """Load and validate a single JSON benchmark task definition."""
    raw = json.loads(task_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{task_path}: task file must contain a JSON object")
    for required in ("task_id", "title", "category", "language", "prompt"):
        if not isinstance(raw.get(required), str) or not raw[required].strip():
            raise ValueError(f"{task_path}: missing required string field {required!r}")
    blood_version = raw.get("blood_version", "")
    if not isinstance(blood_version, str):
        raise ValueError(f"{task_path}: 'blood_version' must be a string")
    if raw["language"] == "blood" and not blood_version.strip():
        raise ValueError(f"{task_path}: Blood tasks require non-empty 'blood_version'")
    task_id = raw["task_id"].strip()
    if not _SAFE_TASK_ID_RE.match(task_id):
        raise ValueError(f"{task_path}: invalid task_id {task_id!r}")
    for bool_field in ("requires_native", "requires_verify"):
        val = raw.get(bool_field, False)
        if type(val) is not bool:
            raise ValueError(f"{task_path}: {bool_field!r} must be a JSON boolean")
    baseline_files = raw.get("baseline_files")
    reference_files = raw.get("reference_files")
    if not isinstance(baseline_files, dict) or not baseline_files:
        raise ValueError(f"{task_path}: baseline_files must be a non-empty object")
    if not isinstance(reference_files, dict) or not reference_files:
        raise ValueError(f"{task_path}: reference_files must be a non-empty object")
    return BenchmarkTask(
        task_id=task_id,
        title=raw["title"],
        category=raw["category"],
        language=raw["language"],
        blood_version=blood_version,
        prompt=raw["prompt"],
        editable_files=_require_str_list(raw, "editable_files", task_path),
        protected_files=_require_str_list(raw, "protected_files", task_path),
        allowed_caps=_require_str_list(raw, "allowed_caps", task_path),
        requires_native=bool(raw.get("requires_native", False)),
        requires_verify=bool(raw.get("requires_verify", False)),
        baseline_files={str(k): str(v) for k, v in baseline_files.items()},
        reference_files={str(k): str(v) for k, v in reference_files.items()},
    )


def load_tasks(
    tasks_dir: Path,
    *,
    language: str | None = None,
) -> tuple[BenchmarkTask, ...]:
    """Load all *.json benchmark tasks recursively, optionally filtered by language."""
    if not tasks_dir.is_dir():
        raise ValueError(f"tasks directory does not exist or is not a directory: {tasks_dir}")
    tasks = [load_task(path) for path in sorted(tasks_dir.rglob("*.json"))]
    if language and language != "all":
        tasks = [task for task in tasks if task.language == language]
    if not tasks:
        raise ValueError(
            f"no benchmark task JSON files found under: {tasks_dir} (language={language!r})"
        )
    seen: set[str] = set()
    for task in tasks:
        if task.task_id in seen:
            raise ValueError(f"duplicate task_id: {task.task_id}")
        seen.add(task.task_id)
    return tuple(tasks)


def _write_files(root: Path, files: Mapping[str, str]) -> None:
    resolved_root = root.resolve()
    for rel, content in files.items():
        target = (root / rel).resolve()
        target.relative_to(resolved_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def verify_task_integrity(
    task: BenchmarkTask,
    verifier: BloodVerificationRunner,
) -> TaskIntegrityResult:
    """Enforce integrity gate: baseline MUST fail, reference MUST stay in scope and pass."""
    out_of_scope = sorted(set(task.reference_files) - set(task.editable_files))
    if out_of_scope:
        return TaskIntegrityResult(
            task_id=task.task_id,
            baseline_failed=False,
            reference_passed=False,
            valid=False,
            baseline_stage="",
            reference_stage="reference_scope",
            notes=f"INVALID: reference_files outside editable_files: {', '.join(out_of_scope)}",
        )

    with tempfile.TemporaryDirectory(prefix="blood_integrity_") as tmp:
        root = Path(tmp)
        _write_files(root, task.baseline_files)
        protected_hashes = snapshot_file_hashes(root, task.protected_files)
        baseline_pkg = task.baseline_files.get("package.blood")

        base_report = verifier.verify_workspace(
            root,
            baseline_package_text=baseline_pkg,
            allowed_caps=task.allowed_caps,
            protected_hashes=protected_hashes,
            run_native=task.requires_native,
            run_verify=task.requires_verify,
        )

        merged_ref = dict(task.baseline_files)
        merged_ref.update(task.reference_files)
        _write_files(root, merged_ref)
        ref_report = verifier.verify_workspace(
            root,
            baseline_package_text=baseline_pkg,
            allowed_caps=task.allowed_caps,
            protected_hashes=protected_hashes,
            run_native=task.requires_native,
            run_verify=task.requires_verify,
        )

    baseline_failed = not base_report.passed
    reference_passed = ref_report.passed
    notes: list[str] = []
    if not baseline_failed:
        notes.append("INVALID: untouched baseline passed unexpectedly")
    if not reference_passed:
        notes.append(f"INVALID: reference solution failed at stage {ref_report.failed_stage}")
    return TaskIntegrityResult(
        task_id=task.task_id,
        baseline_failed=baseline_failed,
        reference_passed=reference_passed,
        valid=baseline_failed and reference_passed,
        baseline_stage=base_report.failed_stage,
        reference_stage=ref_report.failed_stage,
        notes="; ".join(notes),
    )


def summarize_attempts(
    attempts: list[AttemptResult] | tuple[AttemptResult, ...],
) -> BenchmarkSummary:
    """Aggregate multi-turn AttemptResult records into a 4-bucket scorecard."""
    by_task: dict[str, list[AttemptResult]] = {}
    for item in attempts:
        by_task.setdefault(item.task_id, []).append(item)

    total_tasks = len(by_task)
    pass_at_1 = 0
    pass_at_k = 0
    passing_turns: list[int] = []
    bucket_counts = {
        "none": 0,
        "format_or_protocol": 0,
        "compiler_or_effect_or_cap": 0,
        "timeout_or_transport": 0,
        "logic_or_test_or_verify": 0,
    }
    by_category: dict[str, dict[str, int]] = {}
    by_language: dict[str, dict[str, int]] = {}

    for task_attempts in by_task.values():
        ordered = sorted(task_attempts, key=lambda a: a.turn)
        first = ordered[0]
        final = ordered[-1]
        if first.passed:
            pass_at_1 += 1
        passed_attempt = next((a for a in ordered if a.passed), None)
        if passed_attempt is not None:
            pass_at_k += 1
            passing_turns.append(passed_attempt.turn)
            bucket_counts["none"] += 1
        else:
            bucket_counts[final.failure_bucket] = bucket_counts.get(final.failure_bucket, 0) + 1

        cat_stat = by_category.setdefault(
            first.category, {"tasks": 0, "pass_at_1": 0, "pass_at_k": 0}
        )
        cat_stat["tasks"] += 1
        if first.passed:
            cat_stat["pass_at_1"] += 1
        if passed_attempt is not None:
            cat_stat["pass_at_k"] += 1

        lang_stat = by_language.setdefault(
            first.language, {"tasks": 0, "pass_at_1": 0, "pass_at_k": 0}
        )
        lang_stat["tasks"] += 1
        if first.passed:
            lang_stat["pass_at_1"] += 1
        if passed_attempt is not None:
            lang_stat["pass_at_k"] += 1

    return BenchmarkSummary(
        total_tasks=total_tasks,
        pass_at_1=pass_at_1,
        pass_at_k=pass_at_k,
        pass_at_1_rate=round(pass_at_1 / total_tasks, 4) if total_tasks else 0.0,
        pass_at_k_rate=round(pass_at_k / total_tasks, 4) if total_tasks else 0.0,
        mean_turns_on_pass=round(sum(passing_turns) / len(passing_turns), 3)
        if passing_turns
        else 0.0,
        bucket_counts=bucket_counts,
        by_category=by_category,
        by_language=by_language,
    )
