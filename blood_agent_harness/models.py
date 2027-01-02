"""Immutable data models for blood-agent-harness."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from types import MappingProxyType
from typing import Any

FAILURE_BUCKETS: frozenset[str] = frozenset(
    {
        "none",
        "format_or_protocol",
        "compiler_or_effect_or_cap",
        "timeout_or_transport",
        "logic_or_test_or_verify",
    }
)

SKILL_TIERS: dict[str, int] = {
    "micro": 400,
    "compact": 1200,
    "full": 3000,
}


def freeze_value(value: Any) -> Any:
    """Recursively freeze dicts/lists into MappingProxyType/tuples."""
    if isinstance(value, Mapping):
        return MappingProxyType({str(k): freeze_value(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(freeze_value(item) for item in value)
    if isinstance(value, tuple):
        return tuple(freeze_value(item) for item in value)
    return value


def unfreeze_value(value: Any) -> Any:
    """Convert frozen MappingProxyType/tuple trees back into JSON-serializable dicts/lists."""
    if isinstance(value, Mapping):
        return {str(k): unfreeze_value(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [unfreeze_value(item) for item in value]
    if isinstance(value, list):
        return [unfreeze_value(item) for item in value]
    return value


@dataclass(frozen=True)
class CliCapabilities:
    """Probed CLI flags supported by a pinned Blood compiler binary."""

    version_line: str
    semver: str
    has_check: bool
    has_lint: bool
    has_lint_json: bool
    has_vm_test: bool
    has_native_test: bool
    has_verify: bool
    has_rewrite: bool
    supports_frozen: bool
    has_json_global: bool = False
    has_read_only_store: bool = False
    has_all_errors: bool = False
    has_guide: bool = False
    has_map: bool = False
    has_show: bool = False
    has_test_timeout: bool = False

    def to_dict(self) -> dict[str, Any]:
        optional_bools = (
            "has_json_global",
            "has_read_only_store",
            "has_all_errors",
            "has_guide",
            "has_map",
            "has_show",
            "has_test_timeout",
        )
        raw = asdict(self)
        # Preserve v0.1 pack SHA-256 compatibility when all optional v0.2 flags are False.
        if not any(raw[k] for k in optional_bools):
            for k in optional_bools:
                raw.pop(k, None)
        return raw

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CliCapabilities:
        required_bools = (
            "has_check",
            "has_lint",
            "has_lint_json",
            "has_vm_test",
            "has_native_test",
            "has_verify",
            "has_rewrite",
            "supports_frozen",
        )
        optional_bools = (
            "has_json_global",
            "has_read_only_store",
            "has_all_errors",
            "has_guide",
            "has_map",
            "has_show",
            "has_test_timeout",
        )
        for field_name in required_bools:
            if type(data.get(field_name)) is not bool:
                raise ValueError(f"CliCapabilities.{field_name} must be a boolean")
        opt_values: dict[str, bool] = {}
        for field_name in optional_bools:
            val = data.get(field_name, False)
            if type(val) is not bool:
                raise ValueError(f"CliCapabilities.{field_name} must be a boolean")
            opt_values[field_name] = val
        return cls(
            version_line=str(data["version_line"]),
            semver=str(data["semver"]),
            has_check=data["has_check"],
            has_lint=data["has_lint"],
            has_lint_json=data["has_lint_json"],
            has_vm_test=data["has_vm_test"],
            has_native_test=data["has_native_test"],
            has_verify=data["has_verify"],
            has_rewrite=data["has_rewrite"],
            supports_frozen=data["supports_frozen"],
            **opt_values,
        )


@dataclass(frozen=True)
class Diagnostic:
    """Normalized compiler, linter, or verifier diagnostic."""

    file: str
    line: int
    column: int
    severity: str
    code: str
    message: str
    hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CapabilityDiff:
    """Result of checking package.blood capability ceiling compliance."""

    baseline_caps: tuple[str, ...]
    candidate_caps: tuple[str, ...]
    allowed_caps: tuple[str, ...]
    added_caps: tuple[str, ...]
    removed_caps: tuple[str, ...]
    violated_caps: tuple[str, ...]
    toolchain_changed: bool
    passed: bool
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseline_caps": list(self.baseline_caps),
            "candidate_caps": list(self.candidate_caps),
            "allowed_caps": list(self.allowed_caps),
            "added_caps": list(self.added_caps),
            "removed_caps": list(self.removed_caps),
            "violated_caps": list(self.violated_caps),
            "toolchain_changed": self.toolchain_changed,
            "passed": self.passed,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class VerificationStageResult:
    """Outcome of a single verification stage (check, lint, vm_test, native_test, verify)."""

    stage: str
    command: tuple[str, ...]
    passed: bool
    skipped: bool
    timed_out: bool
    exit_code: int
    duration_ms: float
    diagnostics: tuple[Diagnostic, ...] = ()
    stderr_excerpt: str = ""
    is_infra_failure: bool = False
    vm_tests: dict[str, int | None] | None = None
    native_tests: dict[str, int | None] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "command": list(self.command),
            "passed": self.passed,
            "skipped": self.skipped,
            "timed_out": self.timed_out,
            "exit_code": self.exit_code,
            "duration_ms": round(self.duration_ms, 3),
            "diagnostics": [d.to_dict() for d in self.diagnostics],
            "stderr_excerpt": self.stderr_excerpt,
            "is_infra_failure": self.is_infra_failure,
            **({"vm_tests": self.vm_tests} if self.vm_tests is not None else {}),
            **({"native_tests": self.native_tests} if self.native_tests is not None else {}),
        }


@dataclass(frozen=True)
class VerificationReport:
    """Aggregate result of running the deterministic 4-stage Blood verification ladder."""

    passed: bool
    failure_bucket: str
    failed_stage: str
    total_duration_ms: float
    capability_diff: CapabilityDiff | None
    tampered_files: tuple[str, ...]
    stages: tuple[VerificationStageResult, ...]
    diagnostics: tuple[Diagnostic, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "failure_bucket": self.failure_bucket,
            "failed_stage": self.failed_stage,
            "total_duration_ms": round(self.total_duration_ms, 3),
            "capability_diff": self.capability_diff.to_dict() if self.capability_diff else None,
            "tampered_files": list(self.tampered_files),
            "stages": [s.to_dict() for s in self.stages],
            "diagnostics": [d.to_dict() for d in self.diagnostics],
        }


@dataclass(frozen=True)
class AttemptResult:
    """Single scored task attempt using explicit 4-bucket accounting."""

    task_id: str
    category: str
    language: str
    model: str
    blood_version: str
    pack_sha256: str
    turn: int
    passed: bool
    failure_bucket: str
    failed_stage: str
    latency_ms: float
    diagnostics_count: int = 0

    def __post_init__(self) -> None:
        if self.failure_bucket not in FAILURE_BUCKETS:
            raise ValueError(f"unsupported failure_bucket: {self.failure_bucket}")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TrajectoryRecord:
    """Structured repair trajectory for offline analysis or future RLVR/DPO filtering."""

    task_id: str
    blood_version: str
    pack_sha256: str
    model: str
    turn: int
    candidate_files: Mapping[str, str]
    failure_bucket: str
    diagnostics: tuple[Diagnostic, ...]
    passed: bool
    latency_ms: float
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    finish_reason: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "candidate_files", freeze_value(dict(self.candidate_files)))

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "task_id": self.task_id,
            "blood_version": self.blood_version,
            "pack_sha256": self.pack_sha256,
            "model": self.model,
            "turn": self.turn,
            "candidate_files": unfreeze_value(self.candidate_files),
            "failure_bucket": self.failure_bucket,
            "diagnostics": [d.to_dict() for d in self.diagnostics],
            "passed": self.passed,
            "latency_ms": round(self.latency_ms, 3),
        }
        if self.prompt_tokens is not None:
            out["prompt_tokens"] = self.prompt_tokens
        if self.completion_tokens is not None:
            out["completion_tokens"] = self.completion_tokens
        if self.finish_reason is not None:
            out["finish_reason"] = self.finish_reason
        return out


@dataclass(frozen=True)
class SnippetCheckResult:
    """Result of compiling a single fenced Blood snippet from a prompt card."""

    source_file: str
    snippet_index: int
    passed: bool
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ToolchainPack:
    """Immutable, version-pinned Blood toolchain pack."""

    schema: str
    blood_version: str
    compiler_sha256: str
    pack_sha256: str
    capabilities: CliCapabilities
    skills: Mapping[str, str]
    skill_sha256: Mapping[str, str]
    skill_token_estimates: Mapping[str, int]
    stdlib_index: Mapping[str, Any]
    diagnostics_map: tuple[Mapping[str, str], ...]
    snippet_checks: tuple[SnippetCheckResult, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "skills", freeze_value(dict(self.skills)))
        object.__setattr__(self, "skill_sha256", freeze_value(dict(self.skill_sha256)))
        object.__setattr__(
            self, "skill_token_estimates", freeze_value(dict(self.skill_token_estimates))
        )
        object.__setattr__(self, "stdlib_index", freeze_value(self.stdlib_index))
        object.__setattr__(
            self,
            "diagnostics_map",
            tuple(freeze_value(dict(entry)) for entry in self.diagnostics_map),
        )

    def skill_for_tier(self, tier: str) -> str:
        normalized = tier.strip().lower()
        if normalized not in self.skills:
            raise ValueError(f"unsupported skill tier: {tier}")
        return self.skills[normalized]

    def to_manifest_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "blood_version": self.blood_version,
            "compiler_sha256": self.compiler_sha256,
            "pack_sha256": self.pack_sha256,
            "capabilities": self.capabilities.to_dict(),
            "skill_sha256": unfreeze_value(self.skill_sha256),
            "skill_token_estimates": unfreeze_value(self.skill_token_estimates),
            "snippet_checks": [s.to_dict() for s in self.snippet_checks],
        }


@dataclass(frozen=True)
class PackDiffReport:
    """Structured breaking-change report between two Blood toolchain packs."""

    from_version: str
    to_version: str
    added_flags: tuple[str, ...]
    removed_flags: tuple[str, ...]
    added_stdlib_symbols: tuple[str, ...]
    removed_stdlib_symbols: tuple[str, ...]
    changed_stdlib_symbols: tuple[str, ...]
    failed_snippets: tuple[SnippetCheckResult, ...]
    canary_passed: bool | None
    canary_notes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "from_version": self.from_version,
            "to_version": self.to_version,
            "added_flags": list(self.added_flags),
            "removed_flags": list(self.removed_flags),
            "added_stdlib_symbols": list(self.added_stdlib_symbols),
            "removed_stdlib_symbols": list(self.removed_stdlib_symbols),
            "changed_stdlib_symbols": list(self.changed_stdlib_symbols),
            "failed_snippets": [s.to_dict() for s in self.failed_snippets],
            "canary_passed": self.canary_passed,
            "canary_notes": list(self.canary_notes),
        }


@dataclass(frozen=True)
class BenchmarkTask:
    """Specification for a single integrity-gated Blood benchmark task."""

    task_id: str
    title: str
    category: str
    language: str
    blood_version: str
    prompt: str
    editable_files: tuple[str, ...]
    protected_files: tuple[str, ...]
    allowed_caps: tuple[str, ...]
    requires_native: bool
    requires_verify: bool
    baseline_files: Mapping[str, str]
    reference_files: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "baseline_files", freeze_value(dict(self.baseline_files)))
        object.__setattr__(self, "reference_files", freeze_value(dict(self.reference_files)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "title": self.title,
            "category": self.category,
            "language": self.language,
            "blood_version": self.blood_version,
            "prompt": self.prompt,
            "editable_files": list(self.editable_files),
            "protected_files": list(self.protected_files),
            "allowed_caps": list(self.allowed_caps),
            "requires_native": self.requires_native,
            "requires_verify": self.requires_verify,
            "baseline_files": unfreeze_value(self.baseline_files),
            "reference_files": unfreeze_value(self.reference_files),
        }
