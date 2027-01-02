"""CLI entrypoint for blood-agent-harness (`blood-harness`)."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, BinaryIO

from .benchmark import load_tasks, summarize_attempts, verify_task_integrity
from .capabilities import parse_package_blood, parse_package_blood_file
from .diagnostics import load_diagnostics_map
from .models import CliCapabilities
from .pack import (
    atomic_write_text,
    build_pack,
    default_command_runner,
    extract_stdlib_from_compiler,
    load_pack,
    offline_blood_env,
    probe_compiler,
    sha256_file,
    upgrade_dry_run,
)
from .runner import BloodVerificationRunner, CompilerLookupTool, OpenAICompatibleClient, RepairLoop
from .verifiers import (
    MultiLanguageVerificationRunner,
    PythonVerificationRunner,
    RustVerificationRunner,
)


def _resolve_binary_path(bin_arg: str) -> Path | None:
    candidate = Path(bin_arg)
    if candidate.is_file():
        return candidate
    found = shutil.which(bin_arg)
    return Path(found) if found else None


def _cmd_pack_build(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    if args.probe_compiler:
        caps = probe_compiler(args.blood_bin)
        blood_version = args.version or caps.semver
        resolved = _resolve_binary_path(args.blood_bin)
        compiler_sha = sha256_file(resolved) if resolved else ""
    else:
        if not args.version:
            raise ValueError("--version is required when --probe-compiler is not set")
        blood_version = args.version
        compiler_sha = args.compiler_sha256 or ""
        caps = CliCapabilities(
            version_line=f"blood {blood_version}",
            semver=blood_version,
            has_check=True,
            has_lint=True,
            has_lint_json=args.lint_json,
            has_vm_test=True,
            has_native_test=True,
            has_verify=args.has_verify,
            has_rewrite=args.has_rewrite,
            supports_frozen=True,
            has_json_global=args.modern_cli,
            has_read_only_store=args.modern_cli,
            has_all_errors=args.modern_cli,
            has_guide=args.modern_cli,
            has_map=args.modern_cli,
            has_show=args.modern_cli,
            has_test_timeout=args.modern_cli,
        )

    upstream_md = Path(args.upstream_skill).read_text(encoding="utf-8")
    pitfalls_md = Path(args.pitfalls).read_text(encoding="utf-8")
    exemplars_md = Path(args.exemplars).read_text(encoding="utf-8") if args.exemplars else ""
    stdlib_index = (
        json.loads(Path(args.stdlib_index).read_text(encoding="utf-8"))
        if args.stdlib_index
        else (
            extract_stdlib_from_compiler(
                args.blood_bin,
                blood_version=blood_version,
                read_only_store=caps.has_read_only_store,
            )
            if args.extract_stdlib
            else {}
        )
    )
    diag_map = load_diagnostics_map(Path(args.diagnostics_map) if args.diagnostics_map else None)
    pack = build_pack(
        out_dir=Path(args.out),
        blood_version=blood_version,
        capabilities=caps,
        upstream_skill_md=upstream_md,
        pitfalls_md=pitfalls_md,
        exemplars_md=exemplars_md,
        stdlib_index=stdlib_index,
        diagnostics_map=diag_map,
        compiler_sha256=compiler_sha,
        verify_with_compiler=args.verify_snippets,
        blood_bin=args.blood_bin,
    )
    return 0, pack.to_manifest_dict()


def _cmd_pack_upgrade(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    old_pack = load_pack(Path(args.from_pack))
    new_pack = load_pack(Path(args.to_pack))
    report = upgrade_dry_run(
        old_pack=old_pack,
        new_pack=new_pack,
        canary_workspace=Path(args.canary_workspace) if args.canary_workspace else None,
        blood_bin=args.blood_bin,
    )
    exit_code = 1 if report.canary_passed is False else 0
    return exit_code, report.to_dict()


def _write_git_blob(batch: BinaryIO, oid: bytes, target: Path) -> None:
    header = batch.readline(128).removesuffix(b"\n").split(b" ")
    if len(header) != 3 or header[:2] != [oid, b"blob"] or not header[2].isdigit():
        raise ValueError(f"missing or invalid Git blob: {oid.decode('ascii')}")
    remaining = int(header[2])
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        while remaining:
            chunk = batch.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise ValueError("truncated Git blob")
            stream.write(chunk)
            remaining -= len(chunk)
    if batch.read(1) != b"\n":
        raise ValueError("invalid Git blob terminator")


def _copy_git_package(
    workspace: Path, dest: Path, timeout: float, head: str | None
) -> str:
    """Materialize a committed or indexed package tree as raw blobs, without checkout filters."""
    def read(
        *args: str, requests: bytes | None = None, output: BinaryIO | None = None
    ) -> bytes:
        try:
            result = subprocess.run(
                ["git", *args], cwd=workspace, input=requests, timeout=timeout,
                stdout=output if output is not None else subprocess.PIPE, stderr=subprocess.PIPE,
                env=dict(offline_blood_env(), GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL=""),
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("timed out reading the Git package") from exc
        if result.returncode:
            raise ValueError(result.stderr.decode(errors="replace").strip() or "Git package error")
        return result.stdout or b""

    if head is not None:
        tree = read("rev-parse", "--verify", f"{head}:./").strip().decode("ascii")
    else:
        # Git exports GIT_INDEX_FILE even for ordinary pre-commit hooks. Query
        # the package worktree without that override before trusting the path.
        index = os.environ.get("GIT_INDEX_FILE")
        if index:
            default = read("rev-parse", "--path-format=absolute", "--git-path", "index")
            expected = Path(os.fsdecode(default.removesuffix(b"\n")))
            if Path(index).resolve() != expected.resolve():
                raise ValueError("--staged requires the worktree's default Git index")

        prefix = os.fsdecode(read("rev-parse", "--show-prefix").removesuffix(b"\n"))
        tree = read("write-tree", f"--prefix={prefix}").strip().decode("ascii")
    dest.mkdir()
    files = []
    for entry in read("ls-tree", "--full-tree", "-rz", tree).split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.split()
        relative = Path(os.fsdecode(name))
        if relative.is_absolute() or ".." in relative.parts or ".git" in relative.parts:
            raise ValueError("invalid path in Git package")
        if mode not in (b"100644", b"100755") or kind != b"blob":
            raise ValueError(f"expected a regular file in Git package: {relative}")
        if ".blood-cache" in relative.parts:
            continue
        files.append((oid, dest / relative, mode))

    # Spool to disk so the timeout covers the whole batch without buffering
    # every file in memory or blocking on simultaneous pipe reads and writes.
    if files:
        with tempfile.TemporaryFile() as batch:
            read("cat-file", "--batch", requests=b"".join(oid + b"\n" for oid, _, _ in files),
                 output=batch)
            batch.seek(0)
            for oid, target, mode in files:
                _write_git_blob(batch, oid, target)
                if mode == b"100755":
                    target.chmod(0o755)
            if batch.read(1):
                raise ValueError("unexpected data after Git package")
    return tree


def _cmd_verify(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    workspace = Path(args.workspace)
    if args.git_base is None and args.git_target is None:
        if args.staged or args.git_head is not None:
            error = (
                "--staged requires --git-base" if args.staged
                else "--git-head requires --git-base or --git-target"
            )
            return 2, {
                "passed": False, "failed_stage": "setup", "stages": [],
                "error": error,
            }
        return _verify_package(args, workspace)

    def git(*command: str) -> str:
        # Never borrow a caller's Git index or fetch missing partial-clone objects.
        env = dict(offline_blood_env(), GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
        rc, output, error = default_command_runner(
            ["git", *command], workspace, env, args.timeout_s
        )
        if rc:
            raise ValueError(error.strip() or "could not read local Git baseline")
        return output

    def resolve(rev: str) -> str:
        return git("rev-parse", "--verify", "--end-of-options", rev + "^{commit}").strip()

    try:
        target = None
        head = resolve(args.git_head) if args.git_head is not None else None
        if args.git_target is not None:
            if args.staged:
                raise ValueError("--git-target checks commits and cannot be used with --staged")
            if git("rev-parse", "--is-shallow-repository").strip() != "false":
                raise ValueError("cannot determine a reliable base in a shallow clone")
            target = resolve(args.git_target)
            head = head or resolve("HEAD")
            try:
                bases = git("merge-base", "--all", target, head).splitlines()
            except ValueError as exc:
                raise ValueError(f"could not resolve local merge base: {exc}") from exc
            if len(bases) != 1:
                raise ValueError("expected one merge base, choose an explicit --git-base")
            commit = bases[0]
        else:
            commit = resolve(args.git_base)
        manifest = git("cat-file", "blob", f"{commit}:./package.blood")
        with tempfile.TemporaryDirectory(prefix="blood-verify-") as directory:
            root = Path(directory)
            if root.resolve().is_relative_to(workspace.resolve()):
                raise ValueError("temporary directory must be outside the package")
            base = root / "base.blood"
            base.write_text(manifest, encoding="utf-8")
            copy = root / "package"
            if args.staged or head is not None:
                tree = _copy_git_package(workspace, copy, args.timeout_s, head)
            else:
                shutil.copytree(
                    workspace, copy, symlinks=True,
                    ignore=shutil.ignore_patterns(".git", ".blood-cache"),
                )
            options = argparse.Namespace(**vars(args))
            options.baseline_package = str(base)
            options.strict_toolchain = True
            code, result = _verify_package(options, copy)
            if args.staged:
                result["staged_tree"] = tree
            elif head is not None:
                result.update(head_commit=head, head_tree=tree)
            if target is not None:
                result["target_commit"] = target
            return code, dict(result, base_commit=commit)
    except (OSError, ValueError) as exc:
        return 2, {"passed": False, "failed_stage": "setup", "stages": [], "error": str(exc)}


def _verify_package(args: argparse.Namespace, workspace: Path) -> tuple[int, dict[str, Any]]:
    pkg_path = workspace / "package.blood"
    identity: dict[str, str] = {}
    automatic = args.packs_dir is not None or args.toolchains_dir is not None
    strict = args.strict_toolchain or automatic
    blood_bin = args.blood_bin
    try:
        if args.min_native_tests is not None and not args.native:
            raise ValueError("--min-native-tests requires --native")
        baseline_pkg = None
        if args.baseline_package is not None:
            base = Path(args.baseline_package)
            if base.samefile(pkg_path):
                raise ValueError("baseline must be independent of the working package.blood")
            baseline_pkg = base.read_text(encoding="utf-8")
        elif pkg_path.is_file():
            baseline_pkg = pkg_path.read_text(encoding="utf-8")

        pin = parse_package_blood_file(pkg_path).toolchain if strict else ""
        if automatic:
            if args.baseline_package is None or baseline_pkg is None:
                raise ValueError(
                    "automatic selection requires --baseline-package or --git-base"
                )
            base_pin = parse_package_blood(baseline_pkg).toolchain
            identity.update(package=pin, baseline=base_pin)
            if not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", base_pin):
                raise ValueError("expected a stable numeric baseline toolchain pin")
            if base_pin != pin:
                raise ValueError("package toolchain changed from the baseline")
            if args.toolchains_dir is not None:
                blood_bin = str(Path(args.toolchains_dir) / f"v{pin}" / "blood")
        pack = load_pack(
            Path(args.pack) if args.pack is not None else Path(args.packs_dir) / f"blood-{pin}"
        )
        if strict:
            identity.update(package=pin, pack=pack.blood_version, pack_sha256=pack.pack_sha256)
            if pin != pack.blood_version or pin != pack.capabilities.semver:
                raise ValueError("package toolchain does not match the pack")
            # Resolve once so probing and stages use the same path across working directories.
            binary = shutil.which(blood_bin)
            if not binary:
                raise ValueError(f"Blood compiler unavailable: {blood_bin}")
            blood_bin = os.path.abspath(binary)
            rc, out, err = default_command_runner(
                [blood_bin, "--version"], workspace, offline_blood_env(), args.timeout_s
            )
            match = re.match(r"blood\s+(\S+)", (out or err).strip())
            if rc or not match:
                raise ValueError("could not verify blood --version")
            identity["compiler"] = match[1]
            if match[1] != pin:
                raise ValueError("installed compiler does not match the package toolchain")
        verifier = BloodVerificationRunner(
            pack,
            blood_bin=blood_bin,
            preflight_bin=args.preflight_bin,
            scanner_bin=args.scanner_bin,
            stage_timeout_s=args.timeout_s,
            min_vm_tests=args.min_vm_tests,
            min_native_tests=args.min_native_tests,
        )
    except (OSError, ValueError) as exc:
        return 2, {
            "passed": False, "failed_stage": "setup", "stages": [],
            "error": str(exc), "toolchain": identity,
        }
    allowed_caps = tuple(args.allowed_caps) if args.allowed_caps is not None else None
    report = verifier.verify_workspace(
        workspace,
        baseline_package_text=baseline_pkg,
        allowed_caps=allowed_caps,
        run_native=args.native,
        run_verify=args.verify,
    )
    result = report.to_dict()
    if strict:
        result["toolchain"] = identity
    return (0 if report.passed else 1), result


def _cmd_check_tasks(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    pack = load_pack(Path(args.pack))
    tasks = load_tasks(Path(args.tasks_dir), language=args.language)
    blood_verifier = BloodVerificationRunner(
        pack,
        blood_bin=args.blood_bin,
        preflight_bin=args.preflight_bin,
        scanner_bin=args.scanner_bin,
        stage_timeout_s=args.timeout_s,
    )
    verifier = MultiLanguageVerificationRunner(
        blood_verifier,
        rust_verifier=RustVerificationRunner(
            cargo_bin=args.cargo_bin, stage_timeout_s=max(60.0, args.timeout_s)
        ),
        python_verifier=PythonVerificationRunner(stage_timeout_s=args.timeout_s),
    )
    results = [verify_task_integrity(task, verifier).to_dict() for task in tasks]
    all_valid = all(item["valid"] for item in results)
    return (0 if all_valid else 1), {
        "language": args.language,
        "tasks_checked": len(results),
        "all_valid": all_valid,
        "results": results,
    }


def _cmd_run_eval(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    pack = load_pack(Path(args.pack))
    tasks = load_tasks(Path(args.tasks_dir), language=args.language)
    blood_verifier = BloodVerificationRunner(
        pack,
        blood_bin=args.blood_bin,
        preflight_bin=args.preflight_bin,
        scanner_bin=args.scanner_bin,
        stage_timeout_s=args.timeout_s,
    )
    verifier = MultiLanguageVerificationRunner(
        blood_verifier,
        rust_verifier=RustVerificationRunner(
            cargo_bin=args.cargo_bin, stage_timeout_s=max(60.0, args.timeout_s)
        ),
        python_verifier=PythonVerificationRunner(stage_timeout_s=args.timeout_s),
    )
    api_key = os.environ.get(args.api_key_env, "") if args.api_key_env else ""
    client = OpenAICompatibleClient(
        base_url=args.base_url,
        model_name=args.model,
        api_key=api_key,
        timeout_s=args.model_timeout_s,
        temperature=args.temperature,
        max_tokens=args.max_tokens,
        extra_headers={"X-Blood-Pack-SHA256": pack.pack_sha256},
    )
    loop = RepairLoop(
        pack=pack,
        verifier=verifier,
        client=client,
        skill_tier=args.tier,
        max_turns=args.max_turns,
    )
    all_attempts = []
    trajectories_lines: list[str] = []
    total_prompt_tokens = 0
    total_completion_tokens = 0
    for task in tasks:
        with tempfile.TemporaryDirectory(prefix=f"blood_eval_{task.task_id}_") as tmp:
            outcome = loop.run_task(task, Path(tmp))
            all_attempts.extend(outcome.attempts)
            for traj in outcome.trajectories:
                if traj.prompt_tokens is not None:
                    total_prompt_tokens += traj.prompt_tokens
                if traj.completion_tokens is not None:
                    total_completion_tokens += traj.completion_tokens
                trajectories_lines.append(json.dumps(traj.to_dict(), sort_keys=True))

    if args.trajectories_out:
        atomic_write_text(Path(args.trajectories_out), "\n".join(trajectories_lines) + "\n")
    summary = summarize_attempts(all_attempts)
    result = {
        "blood_version": pack.blood_version,
        "pack_sha256": pack.pack_sha256,
        "model": args.model,
        "tier": args.tier,
        "max_turns": args.max_turns,
        "max_tokens": args.max_tokens,
        "temperature": args.temperature,
        "total_prompt_tokens": total_prompt_tokens,
        "total_completion_tokens": total_completion_tokens,
        "summary": summary.to_dict(),
    }
    if args.out:
        atomic_write_text(Path(args.out), json.dumps(result, indent=2, sort_keys=True) + "\n")
    return 0, result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="blood-harness",
        description="Version-adaptive compiler-in-the-loop agent harness for Blood.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("pack-build", help="Compile an immutable Blood Toolchain Pack.")
    p_build.add_argument("--out", required=True)
    p_build.add_argument("--version", default="")
    p_build.add_argument("--upstream-skill", required=True)
    p_build.add_argument("--pitfalls", required=True)
    p_build.add_argument("--exemplars", default="")
    stdlib_grp = p_build.add_mutually_exclusive_group()
    stdlib_grp.add_argument("--stdlib-index", default="")
    stdlib_grp.add_argument("--extract-stdlib", action="store_true")
    p_build.add_argument("--diagnostics-map", default="")
    p_build.add_argument("--compiler-sha256", default="")
    p_build.add_argument("--blood-bin", default="blood")
    p_build.add_argument("--probe-compiler", action="store_true")
    p_build.add_argument("--verify-snippets", action="store_true")
    p_build.add_argument("--lint-json", action="store_true")
    p_build.add_argument("--has-verify", action="store_true")
    p_build.add_argument("--has-rewrite", action="store_true")
    p_build.add_argument(
        "--modern-cli",
        action="store_true",
        help="Mark Blood 0.0.25+ CLI capabilities (--json, --read-only-store, map/show/guide).",
    )

    p_upg = sub.add_parser("pack-upgrade", help="Diff two packs and dry-run canary upgrade.")
    p_upg.add_argument("--from-pack", required=True)
    p_upg.add_argument("--to-pack", required=True)
    p_upg.add_argument("--canary-workspace", default="")
    p_upg.add_argument("--blood-bin", default="blood")

    p_ver = sub.add_parser("verify", help="Run the 4-stage Blood verification ladder.")
    packs = p_ver.add_mutually_exclusive_group(required=True)
    packs.add_argument("--pack")
    packs.add_argument("--packs-dir", help="Select blood-VERSION from the baseline pin")
    p_ver.add_argument("--workspace", required=True)
    p_ver.add_argument(
        "--summary", action="store_true", help="Print a short terminal report instead of JSON"
    )
    source = p_ver.add_mutually_exclusive_group()
    source.add_argument("--git-head", help="Check this commit against --git-base or --git-target")
    source.add_argument(
        "--staged", action="store_true", help="Verify indexed package files with --git-base"
    )
    baseline = p_ver.add_mutually_exclusive_group()
    baseline.add_argument(
        "--git-base", help="Verify a disposable working copy against this local Git revision"
    )
    baseline.add_argument(
        "--git-target", help="Verify HEAD or --git-head against its unique merge base with this ref"
    )
    baseline.add_argument(
        "--baseline-package", help="Compare caps and pin with a separate package.blood"
    )
    p_ver.add_argument(
        "--strict-toolchain", action="store_true",
        help="Require matching package, pack and compiler versions",
    )
    p_ver.add_argument("--allowed-caps", nargs="*", default=None)
    p_ver.add_argument(
        "--min-vm-tests", type=int, help="Require a complete VM summary with at least N passes"
    )
    p_ver.add_argument(
        "--min-native-tests", type=int, help="Require N or more native passes with --native"
    )
    p_ver.add_argument("--native", action="store_true")
    p_ver.add_argument("--verify", action="store_true")
    compilers = p_ver.add_mutually_exclusive_group()
    compilers.add_argument("--blood-bin", default="blood")
    compilers.add_argument("--toolchains-dir", help="Select vVERSION/blood from the baseline pin")
    p_ver.add_argument("--preflight-bin", default="")
    p_ver.add_argument("--scanner-bin", default="")
    p_ver.add_argument("--timeout-s", type=float, default=30.0)

    p_lkp = sub.add_parser("lookup", help="Read-only signature/doc lookup via pack or blood CLI.")
    p_lkp.add_argument("--pack", required=True)
    p_lkp.add_argument("--kind", required=True, choices=("map", "show", "guide"))
    p_lkp.add_argument("--query", required=True)
    p_lkp.add_argument("--blood-bin", default="blood")

    p_chk = sub.add_parser(
        "check-tasks", help="Enforce baseline-fails / reference-passes integrity gate."
    )
    p_chk.add_argument("--pack", required=True)
    p_chk.add_argument("--tasks-dir", required=True)
    p_chk.add_argument("--language", default="blood", choices=("blood", "rust", "python", "all"))
    p_chk.add_argument("--blood-bin", default="blood")
    p_chk.add_argument("--cargo-bin", default="cargo")
    p_chk.add_argument("--preflight-bin", default="")
    p_chk.add_argument("--scanner-bin", default="")
    p_chk.add_argument("--timeout-s", type=float, default=30.0)

    p_eval = sub.add_parser(
        "run-eval", help="Run multi-turn Blood/Rust/Python eval against an OpenAI-compatible model."
    )
    p_eval.add_argument("--pack", required=True)
    p_eval.add_argument("--tasks-dir", required=True)
    p_eval.add_argument("--language", default="blood", choices=("blood", "rust", "python", "all"))
    p_eval.add_argument("--base-url", required=True)
    p_eval.add_argument("--model", required=True)
    p_eval.add_argument("--api-key-env", default="OPENAI_API_KEY")
    p_eval.add_argument("--tier", default="compact", choices=("raw", "micro", "compact", "full"))
    p_eval.add_argument("--max-turns", type=int, default=4)
    p_eval.add_argument("--max-tokens", type=int, default=4096)
    p_eval.add_argument("--temperature", type=float, default=0.1)
    p_eval.add_argument("--blood-bin", default="blood")
    p_eval.add_argument("--cargo-bin", default="cargo")
    p_eval.add_argument("--preflight-bin", default="")
    p_eval.add_argument("--scanner-bin", default="")
    p_eval.add_argument("--timeout-s", type=float, default=30.0)
    p_eval.add_argument("--model-timeout-s", type=float, default=120.0)
    p_eval.add_argument("--out", default="")
    p_eval.add_argument("--trajectories-out", default="")
    return parser


def _cmd_lookup(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    pack = load_pack(Path(args.pack))
    tool = CompilerLookupTool(pack, blood_bin=args.blood_bin)
    if args.kind == "map":
        text = tool.map_signatures(args.query)
    elif args.kind == "show":
        text = tool.show_symbol(args.query)
    else:
        text = tool.guide_topic(args.query)
    return 0, {"kind": args.kind, "query": args.query, "result": text}


def _verification_summary(report: dict[str, Any]) -> str:
    """Keep terminal output bounded, including compiler and Git messages."""
    def line(text: str) -> str:
        clean = " ".join("".join(c if c.isprintable() else " " for c in text).split())
        return clean if len(clean) <= 200 else clean[:197] + "..."

    tree = report.get("staged_tree")
    label = f"Blood staged {tree[:12]}" if tree else "Blood"
    if report.get("head_commit"):
        label = f"Blood commit {report['head_commit'][:12]}"
    if report["passed"]:
        counts = [
            f"{stage[key]['passed']} {engine}"
            for stage in report["stages"]
            for key, engine in (("vm_tests", "VM"), ("native_tests", "native"))
            if key in stage
        ]
        return f"{label} passed" + (" (" + ", ".join(counts) + ")" if counts else "")

    stage = report["failed_stage"]
    lines = [f"{label} failed at {stage}"]
    diagnostics = report.get("diagnostics", [])
    if diagnostics:
        diag = next((d for d in diagnostics if d["severity"] == "error"), diagnostics[0])
        location = f"{diag['file']}:{diag['line']} " if diag["line"] else ""
        if not location and diag["code"] == "TEST_FAILED" and diag["file"] != "<test>":
            location = f"{diag['file']} "
        lines.append(line(f"{location}{diag['code']} {diag['message']}"))
        if diag.get("hint"):
            lines.append(line(diag["hint"]))
    elif report.get("error"):
        lines.append(line(report["error"]))
    elif report["stages"]:
        last = report["stages"][-1]
        lines.append(line(last["stderr_excerpt"] or f"Process exited {last['exit_code']}"))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "pack-build": _cmd_pack_build,
        "pack-upgrade": _cmd_pack_upgrade,
        "verify": _cmd_verify,
        "lookup": _cmd_lookup,
        "check-tasks": _cmd_check_tasks,
        "run-eval": _cmd_run_eval,
    }
    exit_code, result = handlers[args.command](args)
    if args.command == "verify" and args.summary:
        print(_verification_summary(result))
    else:
        print(json.dumps(result, indent=2, sort_keys=True))
    return exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
