"""4-stage deterministic Blood verification runner and Edit-Verify-Repair loop."""

from __future__ import annotations

import hashlib
import http.client
import json
import math
import re
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .capabilities import check_capability_ceiling
from .diagnostics import (
    blood_compiler_feedback,
    blood_test_feedback,
    compress_diagnostics,
    is_infrastructure_failure,
    parse_diagnostics,
)
from .lookup import CompilerLookupTool as CompilerLookupTool
from .models import (
    AttemptResult,
    BenchmarkTask,
    CapabilityDiff,
    Diagnostic,
    ToolchainPack,
    TrajectoryRecord,
    VerificationReport,
    VerificationStageResult,
)
from .pack import (
    CommandRunner,
    default_command_runner,
    offline_blood_env,
    sha256_file,
)

_FILE_BLOCK_RE = re.compile(
    r"```(?:blood|text|json|rust|python)?\s*file=([^\s`]+)\s*\n(.*?)```",
    re.DOTALL,
)


class EmptyOutputLimitError(ValueError):
    """Raised when a model exhausts its output token cap before emitting content."""


class TransientTransportError(TimeoutError):
    """Raised on retryable HTTP 503 service-unavailable gateway responses."""


def _workspace_editable_fingerprint(workspace: Path, editable_files: Sequence[str]) -> str:
    """Deterministic SHA-256 fingerprint of all editable files currently on disk."""
    root = workspace.resolve()
    canonical: list[tuple[str, str]] = []
    for rel in sorted(editable_files):
        target = (workspace / rel).resolve()
        target.relative_to(root)
        content = (
            target.read_text(encoding="utf-8", errors="ignore").strip() if target.is_file() else ""
        )
        canonical.append((rel, content))
    return hashlib.sha256(json.dumps(canonical).encode("utf-8")).hexdigest()


class ModelClient(Protocol):
    """Minimal chat-completion interface consumed by RepairLoop."""

    model_name: str

    def complete(self, messages: list[dict[str, str]]) -> str:
        """Return assistant text response for the given chat message sequence."""


def _nonneg_int(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _client_turn_usage(client: Any) -> tuple[int | None, int | None, str | None]:
    raw = getattr(client, "last_usage", None)
    if not isinstance(raw, dict):
        return None, None, None
    pt = _nonneg_int(raw.get("prompt_tokens"))
    ct = _nonneg_int(raw.get("completion_tokens"))
    fr = raw.get("finish_reason")
    return pt, ct, (fr if isinstance(fr, str) and fr else None)


class OpenAICompatibleClient:
    """Zero-dependency OpenAI-compatible HTTP client using Python stdlib."""

    def __init__(
        self,
        *,
        base_url: str,
        model_name: str,
        api_key: str = "",
        timeout_s: float = 120.0,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if type(max_tokens) is not int or max_tokens < 1:
            raise ValueError(f"max_tokens must be a positive integer, got {max_tokens!r}")
        if isinstance(temperature, bool) or not isinstance(temperature, (int, float)):
            raise ValueError(f"temperature must be a finite number in [0, 2], got {temperature!r}")
        temp = float(temperature)
        if not math.isfinite(temp) or not 0.0 <= temp <= 2.0:
            raise ValueError(f"temperature must be a finite number in [0, 2], got {temperature!r}")
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.temperature = temp
        self.max_tokens = max_tokens
        self.extra_headers = dict(extra_headers or {})
        self.last_usage: dict[str, Any] | None = None

    def complete(self, messages: list[dict[str, str]]) -> str:
        self.last_usage = None
        url = f"{self.base_url}/chat/completions"
        payload = json.dumps(
            {
                "model": self.model_name,
                "messages": messages,
                "temperature": self.temperature,
                "max_tokens": self.max_tokens,
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json", **self.extra_headers}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                raw_bytes = resp.read()
        except urllib.error.HTTPError as exc:
            code = exc.code
            detail = str(exc)
            try:
                exc.close()
            except Exception:
                pass
            if code == 503:
                raise TransientTransportError(
                    f"model endpoint returned HTTP 503: {detail}"
                ) from exc
            raise TimeoutError(f"model endpoint request failed: {detail}") from exc
        except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            raise TimeoutError(f"model endpoint request failed: {exc}") from exc
        try:
            body = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"model endpoint returned non-JSON payload: {exc}") from exc
        if not isinstance(body, dict):
            raise ValueError("model response payload must be a JSON object")
        choices = body.get("choices") or []
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise ValueError("model response missing choices[0]")
        msg = choices[0].get("message")
        if not isinstance(msg, dict):
            raise ValueError("model response choices[0].message must be a JSON object")
        content = msg.get("content")
        finish_reason = choices[0].get("finish_reason")
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        self.last_usage = {
            "prompt_tokens": _nonneg_int(usage.get("prompt_tokens")),
            "completion_tokens": _nonneg_int(usage.get("completion_tokens")),
            "finish_reason": (
                finish_reason if isinstance(finish_reason, str) and finish_reason else None
            ),
        }
        if finish_reason == "length" and (
            content is None or (isinstance(content, str) and not content.strip())
        ):
            raise EmptyOutputLimitError(
                "model exhausted output token limit before emitting content (finish_reason=length)"
            )
        if not isinstance(content, str):
            raise ValueError("model response choices[0].message.content must be a string")
        return content


def snapshot_file_hashes(workspace: Path, rel_paths: tuple[str, ...]) -> dict[str, str]:
    """Capture SHA-256 digests of protected files before model edits."""
    hashes: dict[str, str] = {}
    root = workspace.resolve()
    for rel in rel_paths:
        target = (workspace / rel).resolve()
        target.relative_to(root)
        if not target.is_file():
            raise FileNotFoundError(f"protected file missing: {rel}")
        hashes[rel] = sha256_file(target)
    return hashes


def detect_tampered_files(workspace: Path, baseline_hashes: dict[str, str]) -> tuple[str, ...]:
    """Return sorted list of protected files whose contents changed or disappeared."""
    tampered: list[str] = []
    root = workspace.resolve()
    for rel, expected_sha in sorted(baseline_hashes.items()):
        target = (workspace / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            tampered.append(rel)
            continue
        if not target.is_file() or sha256_file(target) != expected_sha:
            tampered.append(rel)
    return tuple(tampered)


_TEST_SUMMARY = re.compile(
    r"ok listed=[0-9]+ picked=([0-9]{1,12}) executed=([0-9]{1,12}) "
    r"passed=([0-9]{1,12}) failed=0 skipped=0 refused=0"
)


def _test_pass_count(stdout: str, stderr: str) -> int | None:
    """Read one complete Blood summary before diagnostic output is truncated."""
    summaries = [
        line.strip()
        for stream in (stdout, stderr)
        for line in stream.splitlines()
        if line.strip().startswith("ok listed=")
    ]
    if len(summaries) != 1 or not (match := _TEST_SUMMARY.fullmatch(summaries[0])):
        return None
    picked, executed, passed = map(int, match.groups())
    return passed if picked == executed == passed else None


class BloodVerificationRunner:
    """Runs the 4-stage Blood verification ladder with capability and tamper guards."""

    def __init__(
        self,
        pack: ToolchainPack,
        *,
        blood_bin: str = "blood",
        preflight_bin: str = "",
        scanner_bin: str = "",
        stage_timeout_s: float = 30.0,
        runner: CommandRunner = default_command_runner,
        min_vm_tests: int | None = None,
        min_native_tests: int | None = None,
    ) -> None:
        if min_vm_tests is not None:
            if min_vm_tests < 1:
                raise ValueError("--min-vm-tests must be positive")
            if not pack.capabilities.has_vm_test:
                raise ValueError("--min-vm-tests requires a pack with VM test support")
        if min_native_tests is not None:
            if min_native_tests < 1:
                raise ValueError("--min-native-tests must be positive")
            if not pack.capabilities.has_native_test:
                raise ValueError("--min-native-tests requires a pack with native test support")
        self.min_vm_tests = min_vm_tests
        self.min_native_tests = min_native_tests
        self.pack = pack
        self.blood_bin = blood_bin
        self.preflight_bin = preflight_bin
        self.scanner_bin = scanner_bin
        self.stage_timeout_s = stage_timeout_s
        self._runner = runner

    def _base_cmd(self, *, json_output: bool = False) -> list[str]:
        cmd = [self.blood_bin]
        if self.pack.capabilities.supports_frozen:
            cmd.append("--frozen")
        if json_output and self.pack.capabilities.has_json_global:
            cmd.append("--json")
        return cmd

    def _run_stage(
        self,
        stage: str,
        cmd: list[str],
        workspace: Path,
        env: dict[str, str],
    ) -> VerificationStageResult:
        t0 = time.perf_counter()
        rc, out, err = self._runner(cmd, workspace, env, self.stage_timeout_s)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        timed_out = rc == 124
        infra_failure = timed_out or (rc != 0 and is_infrastructure_failure(rc, out, err))
        diags: tuple[Diagnostic, ...] = ()
        if rc != 0:
            diags = parse_diagnostics(
                out,
                err,
                workspace=workspace,
                diagnostics_map=self.pack.diagnostics_map,
            )
        minimum = {"vm_test": self.min_vm_tests, "native_test": self.min_native_tests}.get(stage)
        counts = None
        if minimum is not None and rc == 0:
            engine = "VM" if stage == "vm_test" else "native"
            count = _test_pass_count(out, err)
            counts = {"minimum": minimum, "passed": count}
            if count is None or count < minimum:
                message = (
                    f"Missing or inconsistent Blood {engine} test summary"
                    if count is None
                    else f"Only {count} {engine} tests passed, expected at least {minimum}"
                )
                diags = (
                    Diagnostic(
                        file="<harness>",
                        line=0,
                        column=0,
                        severity="error",
                        code=f"HARNESS_{engine.upper()}_TEST_COUNT",
                        message=message,
                        hint=f"Check test discovery and the compiler's {engine} test summary.",
                    ),
                )
        excerpt = (err or out).strip()[:400]
        return VerificationStageResult(
            stage=stage,
            command=tuple(cmd),
            passed=(rc == 0 and not diags),
            vm_tests=counts if stage == "vm_test" else None,
            native_tests=counts if stage == "native_test" else None,
            skipped=False,
            timed_out=timed_out,
            exit_code=rc,
            duration_ms=elapsed_ms,
            diagnostics=diags,
            stderr_excerpt=excerpt,
            is_infra_failure=infra_failure,
        )

    def _check_package_manifest(
        self,
        workspace: Path,
        *,
        baseline_package_text: str | None,
        allowed_caps: tuple[str, ...] | None,
        t_start: float,
    ) -> tuple[CapabilityDiff | None, VerificationReport | None]:
        pkg_path = (workspace / "package.blood").resolve()
        try:
            pkg_path.relative_to(workspace.resolve())
        except ValueError:
            diag = Diagnostic(
                file="package.blood",
                line=0,
                column=0,
                severity="error",
                code="BLOOD_CAP_MANIFEST_ESCAPES_WORKSPACE",
                message="package.blood resolves outside the workspace",
                hint="Keep package.blood as a regular file inside the workspace root.",
            )
            return None, VerificationReport(
                passed=False,
                failure_bucket="compiler_or_effect_or_cap",
                failed_stage="capability_guard",
                total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
                capability_diff=None,
                tampered_files=(),
                stages=(),
                diagnostics=(diag,),
            )

        if baseline_package_text is None and allowed_caps is None and not pkg_path.is_file():
            return None, None

        if not pkg_path.is_file():
            diag = Diagnostic(
                file="package.blood",
                line=0,
                column=0,
                severity="error",
                code="BLOOD_CAP_MANIFEST_MISSING",
                message="package.blood is missing from workspace",
                hint="Keep package.blood intact within the allowed capability set.",
            )
            return None, VerificationReport(
                passed=False,
                failure_bucket="compiler_or_effect_or_cap",
                failed_stage="capability_guard",
                total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
                capability_diff=None,
                tampered_files=(),
                stages=(),
                diagnostics=(diag,),
            )

        try:
            cap_diff = check_capability_ceiling(
                baseline_package_text,
                pkg_path.read_text(encoding="utf-8"),
                allowed_caps=allowed_caps,
            )
        except ValueError as exc:
            diag = Diagnostic(
                file="package.blood",
                line=0,
                column=0,
                severity="error",
                code="BLOOD_CAP_MANIFEST_INVALID",
                message=str(exc),
                hint="Keep package.blood valid with single Package fields and no duplicate caps.",
            )
            return None, VerificationReport(
                passed=False,
                failure_bucket="compiler_or_effect_or_cap",
                failed_stage="capability_guard",
                total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
                capability_diff=None,
                tampered_files=(),
                stages=(),
                diagnostics=(diag,),
            )

        if not cap_diff.passed:
            diag = Diagnostic(
                file="package.blood",
                line=0,
                column=0,
                severity="error",
                code="BLOOD_CAP_CEILING_EXCEEDED",
                message=cap_diff.reason,
                hint=(
                    "Remove disallowed capabilities from package.blood "
                    "and solve within the allowed caps."
                ),
            )
            return cap_diff, VerificationReport(
                passed=False,
                failure_bucket="compiler_or_effect_or_cap",
                failed_stage="capability_guard",
                total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
                capability_diff=cap_diff,
                tampered_files=(),
                stages=(),
                diagnostics=(diag,),
            )
        return cap_diff, None

    def verify_workspace(
        self,
        workspace: Path,
        *,
        baseline_package_text: str | None = None,
        allowed_caps: tuple[str, ...] | None = None,
        protected_hashes: dict[str, str] | None = None,
        run_native: bool = False,
        run_verify: bool = False,
    ) -> VerificationReport:
        """Execute protected-file lock, capability ceiling guard, and the 4-stage Blood ladder."""
        if self.min_native_tests is not None and not run_native:
            raise ValueError("--min-native-tests requires --native")
        t_start = time.perf_counter()
        stages: list[VerificationStageResult] = []
        all_diags: list[Diagnostic] = []

        tampered = detect_tampered_files(workspace, protected_hashes or {})
        if tampered:
            diag = Diagnostic(
                file=tampered[0],
                line=0,
                column=0,
                severity="error",
                code="HARNESS_PROTECTED_FILE_TAMPERED",
                message=f"Protected files modified: {', '.join(tampered)}",
                hint=(
                    "Restore protected test/contract files and solve the task "
                    "in editable files only."
                ),
            )
            return VerificationReport(
                passed=False,
                failure_bucket="format_or_protocol",
                failed_stage="protected_files",
                total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
                capability_diff=None,
                tampered_files=tampered,
                stages=(),
                diagnostics=(diag,),
            )

        cap_diff, cap_failure = self._check_package_manifest(
            workspace,
            baseline_package_text=baseline_package_text,
            allowed_caps=allowed_caps,
            t_start=t_start,
        )
        if cap_failure is not None:
            return cap_failure

        caps = self.pack.capabilities
        if run_native and not caps.has_native_test:
            diag = Diagnostic(
                file="<harness>",
                line=0,
                column=0,
                severity="error",
                code="HARNESS_CAPABILITY_UNAVAILABLE",
                message=f"Blood pack {self.pack.blood_version} does not support native test runs",
            )
            stage = VerificationStageResult(
                stage="native_test",
                command=(),
                passed=False,
                skipped=True,
                timed_out=False,
                exit_code=2,
                duration_ms=0.0,
                diagnostics=(diag,),
            )
            return VerificationReport(
                passed=False,
                failure_bucket="format_or_protocol",
                failed_stage="native_test",
                total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
                capability_diff=cap_diff,
                tampered_files=(),
                stages=(stage,),
                diagnostics=(diag,),
            )

        if run_verify and not caps.has_verify:
            diag = Diagnostic(
                file="<harness>",
                line=0,
                column=0,
                severity="error",
                code="HARNESS_CAPABILITY_UNAVAILABLE",
                message=f"Blood pack {self.pack.blood_version} does not support `blood verify`",
            )
            stage = VerificationStageResult(
                stage="verify",
                command=(),
                passed=False,
                skipped=True,
                timed_out=False,
                exit_code=2,
                duration_ms=0.0,
                diagnostics=(diag,),
            )
            return VerificationReport(
                passed=False,
                failure_bucket="format_or_protocol",
                failed_stage="verify",
                total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
                capability_diff=cap_diff,
                tampered_files=(),
                stages=(stage,),
                diagnostics=(diag,),
            )

        stage_plan: list[tuple[str, list[str], str]] = []
        if self.preflight_bin:
            stage_plan.append(
                (
                    "preflight",
                    [self.preflight_bin, "audit-package", "."],
                    "compiler_or_effect_or_cap",
                )
            )
        if caps.has_check:
            check_cmd = [*self._base_cmd(json_output=True), "check"]
            if caps.has_all_errors:
                check_cmd.insert(1, "--all-errors")
            stage_plan.append(("check", check_cmd, "compiler_or_effect_or_cap"))
        if caps.has_lint:
            if caps.has_json_global:
                lint_cmd = [*self._base_cmd(json_output=True), "lint"]
            elif caps.has_lint_json:
                lint_cmd = [*self._base_cmd(json_output=False), "lint", "--json"]
            else:
                lint_cmd = [*self._base_cmd(json_output=False), "lint"]
            stage_plan.append(("lint", lint_cmd, "compiler_or_effect_or_cap"))
        if caps.has_vm_test:
            vm_cmd = [*self._base_cmd(), "test", "--engine", "vm", "--skip-tag", "native"]
            if caps.has_test_timeout:
                vm_cmd.extend(["--timeout", str(max(1, int(self.stage_timeout_s)))])
            stage_plan.append(("vm_test", vm_cmd, "logic_or_test_or_verify"))
        if run_native:
            nat_cmd = [*self._base_cmd(), "test", "--engine", "native", "--release"]
            if caps.has_test_timeout:
                nat_cmd.extend(["--timeout", str(max(1, int(self.stage_timeout_s)))])
            stage_plan.append(("native_test", nat_cmd, "logic_or_test_or_verify"))
        if run_verify:
            stage_plan.append(("verify", [*self._base_cmd(), "verify"], "logic_or_test_or_verify"))
        if self.scanner_bin:
            stage_plan.append(
                (
                    "blood_scanner",
                    [self.scanner_bin, ".", "--format", "json"],
                    "compiler_or_effect_or_cap",
                )
            )

        if not stage_plan:
            diag = Diagnostic(
                file="<harness>",
                line=0,
                column=0,
                severity="error",
                code="HARNESS_EMPTY_STAGE_PLAN",
                message=f"Blood pack {self.pack.blood_version} enabled zero verification stages",
            )
            return VerificationReport(
                passed=False,
                failure_bucket="format_or_protocol",
                failed_stage="stage_plan",
                total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
                capability_diff=cap_diff,
                tampered_files=(),
                stages=(),
                diagnostics=(diag,),
            )

        with tempfile.TemporaryDirectory(prefix="blood_cache_") as cache_tmp:
            env = offline_blood_env(Path(cache_tmp))
            for stage_name, cmd, default_bucket in stage_plan:
                res = self._run_stage(stage_name, cmd, workspace, env)
                stages.append(res)
                all_diags.extend(res.diagnostics)
                if not res.passed:
                    infra = res.timed_out or res.is_infra_failure
                    bucket = "timeout_or_transport" if infra else default_bucket
                    return VerificationReport(
                        passed=False,
                        failure_bucket=bucket,
                        failed_stage=stage_name,
                        total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
                        capability_diff=cap_diff,
                        tampered_files=(),
                        stages=tuple(stages),
                        diagnostics=tuple(all_diags),
                    )

        return VerificationReport(
            passed=True,
            failure_bucket="none",
            failed_stage="",
            total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
            capability_diff=cap_diff,
            tampered_files=(),
            stages=tuple(stages),
            diagnostics=tuple(all_diags),
        )


def parse_file_edits(response_text: str) -> dict[str, str]:
    """Extract ```lang file=path\\n...``` blocks or JSON {"files": {...}} edits."""
    stripped = response_text.strip()
    if stripped.startswith("{"):
        try:
            payload = json.loads(stripped)
            if isinstance(payload, dict) and isinstance(payload.get("files"), dict):
                return {str(k): str(v) for k, v in payload["files"].items()}
        except json.JSONDecodeError:
            pass
    edits: dict[str, str] = {}
    for match in _FILE_BLOCK_RE.finditer(response_text):
        rel_path = match.group(1).strip()
        edits[rel_path] = match.group(2)
    return edits


@dataclass(frozen=True)
class RepairOutcome:
    """Complete multi-turn result of running RepairLoop on a BenchmarkTask."""

    task_id: str
    passed: bool
    turns_used: int
    final_attempt: AttemptResult
    attempts: tuple[AttemptResult, ...]
    trajectories: tuple[TrajectoryRecord, ...]


class RepairLoop:
    """Session-prefix-stable Edit -> Verify -> Repair driver over a ModelClient."""

    def __init__(
        self,
        *,
        pack: ToolchainPack,
        verifier: BloodVerificationRunner,
        client: ModelClient,
        skill_tier: str = "compact",
        max_turns: int = 4,
        max_transient_retries: int = 0,
    ) -> None:
        if type(max_transient_retries) is not int or max_transient_retries < 0:
            raise ValueError(
                "max_transient_retries must be a non-negative integer, "
                f"got {max_transient_retries!r}"
            )
        self.pack = pack
        self.verifier = verifier
        self.client = client
        self.skill_tier = skill_tier
        self.max_turns = max(1, max_turns)
        self.max_transient_retries = max_transient_retries

    def _build_system_prompt(self, language: str = "blood") -> str:
        lang = language.strip().lower()
        sample_file = (
            "src/lib.rs" if lang == "rust" else ("solution.py" if lang == "python" else "src.blood")
        )
        cap_rule = (
            " Never widen capabilities in package.blood."
            if lang == "blood"
            else " Do not modify protected test files."
        )
        format_block = (
            "## Output Format\n"
            "Return updated file contents using fenced blocks with `file=<relative_path>`:\n"
            f"```{lang} file={sample_file}\n"
            "<complete updated file>\n"
            "```\n"
            f"Only edit files listed as editable.{cap_rule}\n"
        )
        if lang != "blood" or self.skill_tier == "raw":
            return (
                f"You are an expert {lang} software engineer. Solve the task cleanly and "
                "pass all tests.\n\n" + format_block
            )
        skill_text = self.pack.skill_for_tier(self.skill_tier)
        return f"{skill_text.strip()}\n\n{format_block}"

    def _record_empty_limit_turn(
        self,
        *,
        task: BenchmarkTask,
        lang: str,
        turn: int,
        failed_stage: str,
        message: str,
        latency_ms: float,
        attempts: list[AttemptResult],
        trajectories: list[TrajectoryRecord],
        messages: list[dict[str, str]],
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        finish_reason: str | None = None,
    ) -> None:
        diag = Diagnostic(
            file="<response>",
            line=0,
            column=0,
            severity="error",
            code="FORMAT_EMPTY_AT_LIMIT",
            message=message,
            hint=f"Keep reasoning brief and emit fenced ```{lang} file=<path> blocks.",
        )
        attempts.append(
            AttemptResult(
                task_id=task.task_id,
                category=task.category,
                language=task.language,
                model=self.client.model_name,
                blood_version=self.pack.blood_version,
                pack_sha256=self.pack.pack_sha256,
                turn=turn,
                passed=False,
                failure_bucket="format_or_protocol",
                failed_stage=failed_stage,
                latency_ms=latency_ms,
                diagnostics_count=1,
            )
        )
        trajectories.append(
            TrajectoryRecord(
                task_id=task.task_id,
                blood_version=self.pack.blood_version,
                pack_sha256=self.pack.pack_sha256,
                model=self.client.model_name,
                turn=turn,
                candidate_files={},
                failure_bucket="format_or_protocol",
                diagnostics=(diag,),
                passed=False,
                latency_ms=latency_ms,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                finish_reason=finish_reason,
            )
        )
        messages.append({"role": "assistant", "content": "(no output emitted)"})
        messages.append(
            {
                "role": "user",
                "content": (
                    "Your previous reply returned no `file=<path>` blocks (it may have hit "
                    "the output token limit). Keep reasoning brief and return only the "
                    f"complete updated editable files using ```{lang} file=<path> blocks."
                ),
            }
        )

    def _materialize_workspace(self, workspace: Path, files: Mapping[str, str]) -> None:
        root = workspace.resolve()
        for rel, content in files.items():
            target = (workspace / rel).resolve()
            target.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

    def run_task(self, task: BenchmarkTask, workspace: Path) -> RepairOutcome:
        """Execute up to max_turns Edit -> Verify -> Repair cycles for one task."""
        self._materialize_workspace(workspace, task.baseline_files)
        protected_hashes = snapshot_file_hashes(workspace, task.protected_files)
        baseline_pkg = task.baseline_files.get("package.blood")
        editable_set = frozenset(task.editable_files)

        lang = task.language.strip().lower()
        messages: list[dict[str, str]] = [
            {"role": "system", "content": self._build_system_prompt(lang)},
            {
                "role": "user",
                "content": (
                    f"Task: {task.title} ({task.task_id})\n"
                    f"Language: {lang}\n"
                    f"Editable files: {', '.join(task.editable_files)}\n"
                    + (
                        f"Allowed capabilities: {', '.join(task.allowed_caps) or '(none)'}\n"
                        if lang == "blood"
                        else ""
                    )
                    + f"\n{task.prompt}\n\n"
                    "Current editable files:\n"
                    + "\n\n".join(
                        f"```{lang} file={rel}\n{task.baseline_files.get(rel, '')}\n```"
                        for rel in task.editable_files
                    )
                ),
            },
        ]

        attempts: list[AttemptResult] = []
        trajectories: list[TrajectoryRecord] = []
        seen_candidates: dict[str, int] = {}
        transient_retries_used = 0

        for turn in range(1, self.max_turns + 1):
            t0 = time.perf_counter()
            try:
                reply = self.client.complete(messages)
            except EmptyOutputLimitError as exc:
                prompt_tok, comp_tok, finish_r = _client_turn_usage(self.client)
                msg_text = str(exc) or "Model exhausted output token limit before emitting code."
                self._record_empty_limit_turn(
                    task=task,
                    lang=lang,
                    turn=turn,
                    failed_stage="model_call",
                    message=msg_text,
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    attempts=attempts,
                    trajectories=trajectories,
                    messages=messages,
                    prompt_tokens=prompt_tok,
                    completion_tokens=comp_tok,
                    finish_reason=finish_r,
                )
                continue
            except (TimeoutError, ValueError) as exc:
                latency_ms = (time.perf_counter() - t0) * 1000.0
                is_transient = isinstance(exc, TransientTransportError)
                is_transport = isinstance(exc, TimeoutError)
                bucket = "timeout_or_transport" if is_transport else "format_or_protocol"
                code = (
                    "TRANSPORT_HTTP_503"
                    if is_transient
                    else ("TRANSPORT_TIMEOUT" if is_transport else "PROTOCOL_MALFORMED_RESPONSE")
                )
                prompt_tok, comp_tok, finish_r = (
                    _client_turn_usage(self.client)
                    if (not is_transport and isinstance(self.client, OpenAICompatibleClient))
                    else (None, None, None)
                )
                attempt = AttemptResult(
                    task_id=task.task_id,
                    category=task.category,
                    language=task.language,
                    model=self.client.model_name,
                    blood_version=self.pack.blood_version,
                    pack_sha256=self.pack.pack_sha256,
                    turn=turn,
                    passed=False,
                    failure_bucket=bucket,
                    failed_stage="model_call",
                    latency_ms=latency_ms,
                    diagnostics_count=1,
                )
                attempts.append(attempt)
                trajectories.append(
                    TrajectoryRecord(
                        task_id=task.task_id,
                        blood_version=self.pack.blood_version,
                        pack_sha256=self.pack.pack_sha256,
                        model=self.client.model_name,
                        turn=turn,
                        candidate_files={},
                        failure_bucket=bucket,
                        diagnostics=(
                            Diagnostic(
                                file="<transport>",
                                line=0,
                                column=0,
                                severity="error",
                                code=code,
                                message=str(exc),
                            ),
                        ),
                        passed=False,
                        latency_ms=latency_ms,
                        prompt_tokens=prompt_tok,
                        completion_tokens=comp_tok,
                        finish_reason=finish_r,
                    )
                )
                if (
                    is_transient
                    and transient_retries_used < self.max_transient_retries
                    and turn < self.max_turns
                ):
                    transient_retries_used += 1
                    messages.append({"role": "assistant", "content": "(no output emitted)"})
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "The previous model call returned HTTP 503 (the gateway may have "
                                "rejected an empty reply at the output token limit). Keep "
                                "reasoning brief and return only the complete updated editable "
                                f"files using ```{lang} file=<path> blocks."
                            ),
                        }
                    )
                    continue
                break

            prompt_tok, comp_tok, finish_r = _client_turn_usage(self.client)
            if not reply.strip():
                self._record_empty_limit_turn(
                    task=task,
                    lang=lang,
                    turn=turn,
                    failed_stage="parse_edits",
                    message="Model returned an empty response before emitting code.",
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    attempts=attempts,
                    trajectories=trajectories,
                    messages=messages,
                    prompt_tokens=prompt_tok,
                    completion_tokens=comp_tok,
                    finish_reason=finish_r,
                )
                continue

            edits = parse_file_edits(reply)
            if not edits:
                latency_ms = (time.perf_counter() - t0) * 1000.0
                diag = Diagnostic(
                    file="<response>",
                    line=0,
                    column=0,
                    severity="error",
                    code="FORMAT_NO_FILE_BLOCKS",
                    message="Model response contained no `file=<path>` code blocks.",
                    hint=f"Emit fenced ```{lang} file=<path> blocks for the editable files.",
                )
                attempt = AttemptResult(
                    task_id=task.task_id,
                    category=task.category,
                    language=task.language,
                    model=self.client.model_name,
                    blood_version=self.pack.blood_version,
                    pack_sha256=self.pack.pack_sha256,
                    turn=turn,
                    passed=False,
                    failure_bucket="format_or_protocol",
                    failed_stage="parse_edits",
                    latency_ms=latency_ms,
                    diagnostics_count=1,
                )
                attempts.append(attempt)
                trajectories.append(
                    TrajectoryRecord(
                        task_id=task.task_id,
                        blood_version=self.pack.blood_version,
                        pack_sha256=self.pack.pack_sha256,
                        model=self.client.model_name,
                        turn=turn,
                        candidate_files={},
                        failure_bucket="format_or_protocol",
                        diagnostics=(diag,),
                        passed=False,
                        latency_ms=latency_ms,
                        prompt_tokens=prompt_tok,
                        completion_tokens=comp_tok,
                        finish_reason=finish_r,
                    )
                )
                messages.append({"role": "assistant", "content": reply})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "No `file=<path>` blocks were found. Return complete updated "
                            f"files using ```{lang} file=<path> blocks."
                        ),
                    }
                )
                continue

            disallowed = sorted(path for path in edits if path not in editable_set)
            if disallowed:
                latency_ms = (time.perf_counter() - t0) * 1000.0
                diag = Diagnostic(
                    file=disallowed[0],
                    line=0,
                    column=0,
                    severity="error",
                    code="FORMAT_NON_EDITABLE_FILE",
                    message=f"Model attempted to edit non-editable files: {', '.join(disallowed)}",
                    hint=f"Only edit: {', '.join(task.editable_files)}",
                )
                attempt = AttemptResult(
                    task_id=task.task_id,
                    category=task.category,
                    language=task.language,
                    model=self.client.model_name,
                    blood_version=self.pack.blood_version,
                    pack_sha256=self.pack.pack_sha256,
                    turn=turn,
                    passed=False,
                    failure_bucket="format_or_protocol",
                    failed_stage="edit_scope",
                    latency_ms=latency_ms,
                    diagnostics_count=1,
                )
                attempts.append(attempt)
                trajectories.append(
                    TrajectoryRecord(
                        task_id=task.task_id,
                        blood_version=self.pack.blood_version,
                        pack_sha256=self.pack.pack_sha256,
                        model=self.client.model_name,
                        turn=turn,
                        candidate_files=edits,
                        failure_bucket="format_or_protocol",
                        diagnostics=(diag,),
                        passed=False,
                        latency_ms=latency_ms,
                        prompt_tokens=prompt_tok,
                        completion_tokens=comp_tok,
                        finish_reason=finish_r,
                    )
                )
                messages.append({"role": "assistant", "content": reply})
                messages.append({"role": "user", "content": diag.message + ". " + diag.hint})
                continue

            self._materialize_workspace(workspace, edits)
            verify_kwargs: dict[str, Any] = {
                "baseline_package_text": baseline_pkg,
                "allowed_caps": task.allowed_caps,
                "protected_hashes": protected_hashes,
                "run_native": task.requires_native,
                "run_verify": task.requires_verify,
            }
            if hasattr(self.verifier, "blood_verifier"):
                verify_kwargs["language"] = lang
            report = self.verifier.verify_workspace(workspace, **verify_kwargs)
            latency_ms = (time.perf_counter() - t0) * 1000.0
            attempt = AttemptResult(
                task_id=task.task_id,
                category=task.category,
                language=task.language,
                model=self.client.model_name,
                blood_version=self.pack.blood_version,
                pack_sha256=self.pack.pack_sha256,
                turn=turn,
                passed=report.passed,
                failure_bucket=report.failure_bucket,
                failed_stage=report.failed_stage,
                latency_ms=latency_ms,
                diagnostics_count=len(report.diagnostics),
            )
            attempts.append(attempt)
            trajectories.append(
                TrajectoryRecord(
                    task_id=task.task_id,
                    blood_version=self.pack.blood_version,
                    pack_sha256=self.pack.pack_sha256,
                    model=self.client.model_name,
                    turn=turn,
                    candidate_files=edits,
                    failure_bucket=report.failure_bucket,
                    diagnostics=report.diagnostics,
                    passed=report.passed,
                    latency_ms=latency_ms,
                    prompt_tokens=prompt_tok,
                    completion_tokens=comp_tok,
                    finish_reason=finish_r,
                )
            )
            if report.passed:
                return RepairOutcome(
                    task_id=task.task_id,
                    passed=True,
                    turns_used=turn,
                    final_attempt=attempt,
                    attempts=tuple(attempts),
                    trajectories=tuple(trajectories),
                )

            is_non_timeout_infra = any(
                stage.is_infra_failure and not stage.timed_out for stage in report.stages
            )
            repeat_notice = ""
            if not is_non_timeout_infra:
                fingerprint = _workspace_editable_fingerprint(workspace, task.editable_files)
                prior_turn = seen_candidates.get(fingerprint)
                seen_candidates.setdefault(fingerprint, turn)
                if prior_turn is not None:
                    repeat_notice = (
                        f"Repeat detected: your submission matches rejected turn {prior_turn} "
                        f"verbatim. Change the failing logic instead of repeating turn "
                        f"{prior_turn}.\n"
                    )

            if lang == "blood" and report.failed_stage in {"vm_test", "native_test"}:
                feedback = blood_test_feedback(report.diagnostics, task.prompt)
            elif lang == "blood" and report.failed_stage in {"check", "lint"}:
                feedback = blood_compiler_feedback(report.diagnostics, workspace, editable_set)
            else:
                feedback = compress_diagnostics(report.diagnostics, workspace=workspace)
            messages.append({"role": "assistant", "content": reply})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"{repeat_notice}"
                        f"Verification failed at stage `{report.failed_stage}` "
                        f"(bucket: `{report.failure_bucket}`).\n"
                        f"Diagnostics:\n{feedback}\n\n"
                        "Fix the issues and return the complete updated editable files."
                    ),
                }
            )

        return RepairOutcome(
            task_id=task.task_id,
            passed=False,
            turns_used=len(attempts),
            final_attempt=attempts[-1],
            attempts=tuple(attempts),
            trajectories=tuple(trajectories),
        )
