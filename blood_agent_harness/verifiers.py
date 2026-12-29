"""Rust and Python companion verifiers and multi-language dispatcher."""

from __future__ import annotations

import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

from .diagnostics import is_infrastructure_failure, strip_ansi
from .models import Diagnostic, VerificationReport, VerificationStageResult
from .pack import CommandRunner, default_command_runner, offline_blood_env
from .runner import BloodVerificationRunner, detect_tampered_files


class WorkspaceVerifier(Protocol):
    """Protocol satisfied by Blood, Rust, Python, and multi-language verifiers."""

    def verify_workspace(
        self,
        workspace: Path,
        *,
        baseline_package_text: str | None = None,
        allowed_caps: tuple[str, ...] | None = None,
        protected_hashes: Mapping[str, str] | None = None,
        run_native: bool = False,
        run_verify: bool = False,
        language: str = "blood",
    ) -> VerificationReport: ...


def _tamper_report(tampered: tuple[str, ...], t_start: float) -> VerificationReport:
    diags = tuple(
        Diagnostic(
            file=rel,
            line=0,
            column=0,
            severity="error",
            code="HARNESS_PROTECTED_FILE_TAMPER",
            message=f"protected file was modified or deleted: {rel}",
            hint="Do not edit test or protected files.",
        )
        for rel in tampered
    )
    stage = VerificationStageResult(
        stage="tamper_guard",
        command=(),
        passed=False,
        skipped=False,
        timed_out=False,
        exit_code=2,
        duration_ms=(time.perf_counter() - t_start) * 1000.0,
        diagnostics=diags,
    )
    return VerificationReport(
        passed=False,
        failure_bucket="format_or_protocol",
        failed_stage="tamper_guard",
        total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
        capability_diff=None,
        tampered_files=tampered,
        stages=(stage,),
        diagnostics=diags,
    )


class RustVerificationRunner:
    """Runs `cargo test --offline -q` with protected-file tamper and 4-bucket guards."""

    def __init__(
        self,
        *,
        cargo_bin: str = "cargo",
        stage_timeout_s: float = 60.0,
        runner: CommandRunner = default_command_runner,
    ) -> None:
        self.cargo_bin = cargo_bin
        self.stage_timeout_s = stage_timeout_s
        self._runner = runner

    def verify_workspace(
        self,
        workspace: Path,
        *,
        baseline_package_text: str | None = None,
        allowed_caps: tuple[str, ...] | None = None,
        protected_hashes: Mapping[str, str] | None = None,
        run_native: bool = False,
        run_verify: bool = False,
        language: str = "rust",
    ) -> VerificationReport:
        t_start = time.perf_counter()
        if protected_hashes:
            tampered = detect_tampered_files(workspace, dict(protected_hashes))
            if tampered:
                return _tamper_report(tampered, t_start)

        cmd = [self.cargo_bin, "test", "--offline", "-q"]
        env = offline_blood_env()
        t0 = time.perf_counter()
        rc, out, err = self._runner(cmd, workspace, env, self.stage_timeout_s)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        timed_out = rc == 124
        infra = timed_out or (rc != 0 and is_infrastructure_failure(rc, out, err))
        combined = strip_ansi(f"{err}\n{out}").strip()
        diags: tuple[Diagnostic, ...] = ()
        bucket = "none"
        if rc != 0:
            is_compile = "error[" in combined or "could not compile" in combined
            bucket = (
                "timeout_or_transport"
                if infra
                else ("compiler_or_effect_or_cap" if is_compile else "logic_or_test_or_verify")
            )
            diags = (
                Diagnostic(
                    file="src/lib.rs",
                    line=0,
                    column=0,
                    severity="error",
                    code="RUST_CARGO_FAIL",
                    message=combined[:800] or f"cargo test exited {rc}",
                ),
            )
        stage = VerificationStageResult(
            stage="cargo_test",
            command=tuple(cmd),
            passed=(rc == 0),
            skipped=False,
            timed_out=timed_out,
            exit_code=rc,
            duration_ms=elapsed_ms,
            diagnostics=diags,
            stderr_excerpt=combined[:400],
            is_infra_failure=infra,
        )
        return VerificationReport(
            passed=(rc == 0),
            failure_bucket=bucket,
            failed_stage="" if rc == 0 else "cargo_test",
            total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
            capability_diff=None,
            tampered_files=(),
            stages=(stage,),
            diagnostics=diags,
        )


class PythonVerificationRunner:
    """Runs `python -m pytest -q` with protected-file tamper and 4-bucket guards."""

    def __init__(
        self,
        *,
        python_bin: str = sys.executable,
        stage_timeout_s: float = 30.0,
        runner: CommandRunner = default_command_runner,
    ) -> None:
        self.python_bin = python_bin
        self.stage_timeout_s = stage_timeout_s
        self._runner = runner

    def verify_workspace(
        self,
        workspace: Path,
        *,
        baseline_package_text: str | None = None,
        allowed_caps: tuple[str, ...] | None = None,
        protected_hashes: Mapping[str, str] | None = None,
        run_native: bool = False,
        run_verify: bool = False,
        language: str = "python",
    ) -> VerificationReport:
        t_start = time.perf_counter()
        if protected_hashes:
            tampered = detect_tampered_files(workspace, dict(protected_hashes))
            if tampered:
                return _tamper_report(tampered, t_start)

        cmd = [self.python_bin, "-m", "pytest", "-q"]
        env = offline_blood_env()
        t0 = time.perf_counter()
        rc, out, err = self._runner(cmd, workspace, env, self.stage_timeout_s)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        timed_out = rc == 124
        infra = timed_out or (rc != 0 and is_infrastructure_failure(rc, out, err))
        combined = strip_ansi(f"{out}\n{err}").strip()
        diags: tuple[Diagnostic, ...] = ()
        bucket = "none"
        if rc != 0:
            is_syntax = "SyntaxError" in combined or "IndentationError" in combined
            bucket = (
                "timeout_or_transport"
                if infra
                else ("compiler_or_effect_or_cap" if is_syntax else "logic_or_test_or_verify")
            )
            diags = (
                Diagnostic(
                    file="solution.py",
                    line=0,
                    column=0,
                    severity="error",
                    code="PYTHON_PYTEST_FAIL",
                    message=combined[:800] or f"pytest exited {rc}",
                ),
            )
        stage = VerificationStageResult(
            stage="pytest",
            command=tuple(cmd),
            passed=(rc == 0),
            skipped=False,
            timed_out=timed_out,
            exit_code=rc,
            duration_ms=elapsed_ms,
            diagnostics=diags,
            stderr_excerpt=combined[:400],
            is_infra_failure=infra,
        )
        return VerificationReport(
            passed=(rc == 0),
            failure_bucket=bucket,
            failed_stage="" if rc == 0 else "pytest",
            total_duration_ms=(time.perf_counter() - t_start) * 1000.0,
            capability_diff=None,
            tampered_files=(),
            stages=(stage,),
            diagnostics=diags,
        )


class MultiLanguageVerificationRunner:
    """Dispatches Blood, Rust, and Python workspaces to their dedicated verifier."""

    def __init__(
        self,
        blood_verifier: BloodVerificationRunner,
        *,
        rust_verifier: RustVerificationRunner | None = None,
        python_verifier: PythonVerificationRunner | None = None,
    ) -> None:
        self.blood_verifier = blood_verifier
        self.rust_verifier = rust_verifier or RustVerificationRunner()
        self.python_verifier = python_verifier or PythonVerificationRunner()

    def verify_workspace(
        self,
        workspace: Path,
        *,
        baseline_package_text: str | None = None,
        allowed_caps: tuple[str, ...] | None = None,
        protected_hashes: Mapping[str, str] | None = None,
        run_native: bool = False,
        run_verify: bool = False,
        language: str = "blood",
    ) -> VerificationReport:
        lang = language.strip().lower()
        if lang == "blood":
            return self.blood_verifier.verify_workspace(
                workspace,
                baseline_package_text=baseline_package_text,
                allowed_caps=allowed_caps,
                protected_hashes=protected_hashes,
                run_native=run_native,
                run_verify=run_verify,
            )
        if lang == "rust":
            return self.rust_verifier.verify_workspace(
                workspace, protected_hashes=protected_hashes, language="rust"
            )
        if lang == "python":
            return self.python_verifier.verify_workspace(
                workspace, protected_hashes=protected_hashes, language="python"
            )
        raise ValueError(f"unsupported verification language: {language!r}")
