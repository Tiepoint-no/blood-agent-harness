"""Version-compiled Blood Toolchain Pack builder, snippet verifier, and upgrade dry-runner."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .diagnostics import DEFAULT_DIAGNOSTICS_MAP, load_diagnostics_map
from .models import (
    SKILL_TIERS,
    CliCapabilities,
    PackDiffReport,
    SnippetCheckResult,
    ToolchainPack,
    unfreeze_value,
)

PACK_SCHEMA = "blood_toolchain_pack_v1"
_SEMVER_RE = re.compile(r"\b(\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?)\b")
_BLOOD_FENCE_RE = re.compile(r"```blood\s*\n(.*?)```", re.DOTALL)
_SAFE_ENV_KEYS: tuple[str, ...] = (
    "PATH",
    "HOME",
    "TMPDIR",
    "TEMP",
    "TMP",
    "USER",
    "LANG",
    "LC_ALL",
    "TERM",
    "CC",
    "BLOOD_CC",
)

CommandRunner = Callable[[list[str], Path | None, dict[str, str], float], tuple[int, str, str]]


def estimate_tokens(text: str) -> int:
    """Deterministic lightweight token estimate (ceil(chars / 4))."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text without colliding temp paths."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def reject_flag_injection(arg: str, *, field_name: str = "argument") -> str:
    """Reject user/model-supplied arguments starting with '-' (adopted from blood-mcp)."""
    cleaned = arg.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty")
    if cleaned.startswith("-"):
        raise ValueError(f"{field_name} must not start with '-': {cleaned!r}")
    return cleaned


def default_command_runner(
    cmd: list[str],
    cwd: Path | None,
    env: dict[str, str],
    timeout_s: float,
) -> tuple[int, str, str]:
    """Run a bounded subprocess in its own process group, killing the group on timeout."""
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except FileNotFoundError:
        return 127, "", f"executable not found: {cmd[0]}"
    except (PermissionError, IsADirectoryError) as exc:
        return 126, "", f"executable not runnable ({cmd[0]}): {exc}"

    try:
        out, err = proc.communicate(timeout=timeout_s)
        return proc.returncode, out, err
    except subprocess.TimeoutExpired:
        if hasattr(os, "killpg"):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
        else:  # pragma: no cover
            proc.kill()
        try:
            out, err = proc.communicate(timeout=5.0)
        except subprocess.TimeoutExpired:
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()
            out, err = "", ""
        return 124, out or "", f"command timed out after {timeout_s}s\n{err or ''}".strip()


def offline_blood_env(cache_dir: Path | None = None) -> dict[str, str]:
    """Construct a minimal, secret-free offline environment for Blood CLI execution."""
    env: dict[str, str] = {}
    for key in _SAFE_ENV_KEYS:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    env["BLOOD_TOOLCHAIN"] = "local"
    env["BLOOD_TOOLCHAIN_AUTO"] = "0"
    env["BLOOD_OFFLINE"] = "1"
    if cache_dir is not None:
        env["BLOOD_CACHE_DIR"] = str(cache_dir)
    return env


def probe_compiler(
    blood_bin: str = "blood",
    *,
    runner: CommandRunner = default_command_runner,
    timeout_s: float = 15.0,
) -> CliCapabilities:
    """Probe the pinned Blood binary for version and supported CLI subcommands/flags."""
    env = offline_blood_env()
    rc_v, out_v, err_v = runner([blood_bin, "--version"], None, env, timeout_s)
    version_line = (out_v or err_v).strip().splitlines()[0] if (out_v or err_v).strip() else ""
    if rc_v != 0 or not version_line:
        raise RuntimeError(f"failed to probe Blood compiler ({blood_bin}): {err_v or out_v}")

    match = _SEMVER_RE.search(version_line)
    if not match:
        raise ValueError(f"could not parse Blood semver from version line: {version_line!r}")
    semver = match.group(1)

    rc_help, out_help, err_help = runner([blood_bin, "--help-all"], None, env, timeout_s)
    if rc_help != 0 or not f"{out_help}{err_help}".strip():
        rc_help, out_help, err_help = runner([blood_bin, "--help"], None, env, timeout_s)
    if rc_help != 0:
        raise RuntimeError(
            f"failed to probe `blood --help` (exit={rc_help}): {err_help or out_help}"
        )
    help_text = f"{out_help}\n{err_help}"

    has_check = bool(re.search(r"(?m)^\s+(?:blood\s+)?check\b", help_text))
    has_lint = bool(re.search(r"(?m)^\s+(?:blood\s+)?lint\b", help_text))
    has_verify = bool(re.search(r"(?m)^\s+(?:blood\s+)?verify\b", help_text))
    has_rewrite = bool(re.search(r"(?m)^\s+(?:blood\s+)?rewrite\b", help_text))
    has_guide = bool(re.search(r"(?m)^\s+(?:blood\s+)?guide\b", help_text))
    has_map = bool(re.search(r"(?m)^\s+(?:blood\s+)?map\b", help_text))
    has_show = bool(re.search(r"(?m)^\s+(?:blood\s+)?show\b", help_text))
    supports_frozen = "--frozen" in help_text
    has_json_global = "--json" in help_text
    has_read_only_store = "--read-only-store" in help_text
    has_all_errors = "--all-errors" in help_text
    if has_check and not (has_all_errors and has_read_only_store):
        rc_chk, out_chk, err_chk = runner([blood_bin, "check", "--help"], None, env, timeout_s)
        if rc_chk == 0:
            chk_help = f"{out_chk}\n{err_chk}"
            has_all_errors = has_all_errors or ("--all-errors" in chk_help)
            has_read_only_store = has_read_only_store or ("--read-only-store" in chk_help)

    has_lint_json = False
    if has_lint:
        rc_lint, out_lint, err_lint = runner([blood_bin, "lint", "--help"], None, env, timeout_s)
        if rc_lint != 0:
            raise RuntimeError(
                f"failed to probe `blood lint --help` (exit={rc_lint}): {err_lint or out_lint}"
            )
        has_lint_json = "--json" in f"{out_lint}\n{err_lint}"

    has_vm_test = False
    has_native_test = False
    has_test_timeout = False
    if re.search(r"(?m)^\s+(?:blood\s+)?test\b", help_text):
        rc_test, out_test, err_test = runner([blood_bin, "test", "--help"], None, env, timeout_s)
        if rc_test != 0:
            raise RuntimeError(
                f"failed to probe `blood test --help` (exit={rc_test}): {err_test or out_test}"
            )
        test_help = f"{out_test}\n{err_test}"
        has_vm_test = "--engine" in test_help and "vm" in test_help.lower()
        has_native_test = "--engine" in test_help and "native" in test_help.lower()
        has_test_timeout = "--timeout" in test_help

    return CliCapabilities(
        version_line=version_line,
        semver=semver,
        has_check=has_check,
        has_lint=has_lint,
        has_lint_json=has_lint_json,
        has_vm_test=has_vm_test,
        has_native_test=has_native_test,
        has_verify=has_verify,
        has_rewrite=has_rewrite,
        supports_frozen=supports_frozen,
        has_json_global=has_json_global,
        has_read_only_store=has_read_only_store,
        has_all_errors=has_all_errors,
        has_guide=has_guide,
        has_map=has_map,
        has_show=has_show,
        has_test_timeout=has_test_timeout,
    )


def extract_stdlib_from_compiler(
    blood_bin: str = "blood",
    *,
    blood_version: str = "",
    read_only_store: bool = False,
    runner: CommandRunner = default_command_runner,
    timeout_s: float = 20.0,
) -> dict[str, Any]:
    """Extract stdlib signatures from `blood map --sig 'std.*'` and `blood guide std`."""
    from .diagnostics import strip_ansi

    env = offline_blood_env()
    prefix = [blood_bin, "--read-only-store"] if read_only_store else [blood_bin]
    symbols: dict[str, str] = {}
    rc_map, out_map, err_map = runner([*prefix, "map", "--sig", "std.*"], None, env, timeout_s)
    if rc_map != 0 and "no Blood workspace or package found" in strip_ansi(f"{out_map}\n{err_map}"):
        ver = blood_version.strip()
        if not ver:
            ver = probe_compiler(blood_bin, runner=runner, timeout_s=timeout_s).semver
        with tempfile.TemporaryDirectory(prefix="blood_stdlib_probe_") as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "ws"
            cache_dir = tmp_path / "cache"
            ws.mkdir()
            cache_dir.mkdir()
            (ws / "package.blood").write_text(
                f'Package {{\n  name: "stdlib_probe"\n  version: "0.1.0"\n'
                f'  toolchain: "{ver}"\n  caps: []\n}}\n',
                encoding="utf-8",
            )
            (ws / "main.blood").write_text(
                "namespace stdlib_probe\n\nfn main() {}\n", encoding="utf-8"
            )
            probe_env = offline_blood_env(cache_dir)
            rc_init, out_init, err_init = runner(
                [blood_bin, "--frozen", "check"], ws, probe_env, timeout_s
            )
            if rc_init != 0:
                raise RuntimeError(
                    f"failed to initialize probe workspace for stdlib extraction (exit={rc_init}): "
                    f"{strip_ansi(err_init or out_init).strip()}"
                )
            rc_map, out_map, err_map = runner(
                [*prefix, "map", "--sig", "std.*"], ws, probe_env, timeout_s
            )
    if rc_map != 0:
        raise RuntimeError(
            f"failed to extract stdlib via `blood map --sig std.*` (exit={rc_map}): "
            f"{strip_ansi(err_map or out_map).strip()}"
        )
    sig_re = re.compile(r"\b(std\.[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*)\b")
    for raw_line in strip_ansi(out_map).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.endswith(".blood:"):
            continue
        if line.startswith("std."):
            parts = line.split(None, 1)
            if len(parts) == 2:
                symbols[parts[0].rstrip(":")] = parts[1].strip()
        else:
            m = sig_re.search(line)
            if m:
                sym = m.group(1)
                is_impl = line.startswith("impl")
                if not is_impl or sym not in symbols:
                    symbols[sym] = line
    rc_guide, out_guide, err_guide = runner([blood_bin, "guide", "std"], None, env, timeout_s)
    if rc_guide != 0:
        raise RuntimeError(
            f"failed to extract stdlib guide via `blood guide std` (exit={rc_guide}): "
            f"{strip_ansi(err_guide or out_guide).strip()}"
        )
    guide_full = strip_ansi(out_guide).strip()
    if len(guide_full) > 4000:
        cut = guide_full[:4000].rfind("\n")
        guide_excerpt = guide_full[:cut].rstrip() if cut > 0 else guide_full[:4000]
    else:
        guide_excerpt = guide_full
    return {
        "blood_version": blood_version,
        "source": "compiler_introspection",
        "symbols": symbols,
        "guide_std_excerpt": guide_excerpt,
    }


def extract_blood_snippets(markdown: str) -> tuple[str, ...]:
    """Extract all fenced ```blood code blocks from markdown text."""
    return tuple(
        match.group(1).strip()
        for match in _BLOOD_FENCE_RE.finditer(markdown)
        if match.group(1).strip()
    )


def _wrap_snippet_if_needed(snippet: str) -> str:
    if re.search(r"\bnamespace\s+[A-Za-z_]", snippet):
        return snippet
    return f"namespace snippet_check\n\n{snippet}\n"


def verify_snippets(
    skill_markdowns: Mapping[str, str],
    blood_version: str,
    *,
    blood_bin: str = "blood",
    supports_frozen: bool = True,
    runner: CommandRunner = default_command_runner,
    timeout_s: float = 20.0,
) -> tuple[SnippetCheckResult, ...]:
    """Compile every fenced ```blood snippet in skill cards against the pinned compiler."""
    results: list[SnippetCheckResult] = []
    for source_name, markdown in sorted(skill_markdowns.items()):
        snippets = extract_blood_snippets(markdown)
        for idx, snippet in enumerate(snippets, start=1):
            with tempfile.TemporaryDirectory(prefix="blood_snip_") as tmp:
                tmp_path = Path(tmp)
                root = tmp_path / "ws"
                cache_dir = tmp_path / "cache"
                root.mkdir()
                cache_dir.mkdir()
                pkg = (
                    "Package {\n"
                    '    name: "snippet_check"\n'
                    '    version: "0.1.0"\n'
                    f'    toolchain: "{blood_version}"\n'
                    "    caps: []\n"
                    "}\n"
                )
                (root / "package.blood").write_text(pkg, encoding="utf-8")
                (root / "snippet.blood").write_text(
                    _wrap_snippet_if_needed(snippet), encoding="utf-8"
                )
                cmd = [blood_bin]
                if supports_frozen:
                    cmd.append("--frozen")
                cmd.append("check")
                rc, out, err = runner(cmd, root, offline_blood_env(cache_dir), timeout_s)
                first_err = (
                    (err or out).strip().splitlines()[0][:240] if (err or out).strip() else ""
                )
                msg = "" if rc == 0 else (first_err or f"exit {rc}")
                results.append(
                    SnippetCheckResult(
                        source_file=source_name,
                        snippet_index=idx,
                        passed=(rc == 0),
                        message=msg,
                    )
                )
    return tuple(results)


def _truncate_lines_to_budget(text: str, max_tokens: int) -> str:
    if estimate_tokens(text) <= max_tokens:
        return text.strip() + "\n"
    kept: list[str] = []
    for line in text.splitlines():
        candidate = "\n".join([*kept, line]).strip()
        if estimate_tokens(candidate) > max_tokens:
            break
        kept.append(line)
    return "\n".join(kept).strip() + "\n"


def compile_skill_tiers(
    *,
    blood_version: str,
    upstream_skill_md: str,
    pitfalls_md: str,
    exemplars_md: str = "",
) -> dict[str, str]:
    """Compile Micro, Compact, and Full Blood skill cards from single-source inputs."""
    header = f"# Blood {blood_version} Agent Skill\n\n"
    micro_raw = header + pitfalls_md.strip() + "\n"
    compact_raw = header + pitfalls_md.strip() + "\n\n" + upstream_skill_md.strip() + "\n"
    full_parts = [header.strip(), pitfalls_md.strip(), upstream_skill_md.strip()]
    if exemplars_md.strip():
        full_parts.append(exemplars_md.strip())
    full_raw = "\n\n".join(part for part in full_parts if part) + "\n"

    return {
        "micro": _truncate_lines_to_budget(micro_raw, SKILL_TIERS["micro"]),
        "compact": _truncate_lines_to_budget(compact_raw, SKILL_TIERS["compact"]),
        "full": _truncate_lines_to_budget(full_raw, SKILL_TIERS["full"]),
    }


def _compute_pack_sha256(
    blood_version: str,
    compiler_sha256: str,
    capabilities: CliCapabilities,
    skills: Mapping[str, str],
    stdlib_index: Mapping[str, Any],
    diagnostics_map: Sequence[Mapping[str, str]],
    snippet_checks: tuple[SnippetCheckResult, ...],
) -> str:
    canonical = json.dumps(
        {
            "schema": PACK_SCHEMA,
            "blood_version": blood_version,
            "compiler_sha256": compiler_sha256,
            "capabilities": capabilities.to_dict(),
            "skills": unfreeze_value(skills),
            "stdlib_index": unfreeze_value(stdlib_index),
            "diagnostics_map": [unfreeze_value(item) for item in diagnostics_map],
            "snippet_checks": [s.to_dict() for s in snippet_checks],
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256_bytes(canonical)


def build_pack(
    *,
    out_dir: Path,
    blood_version: str,
    capabilities: CliCapabilities,
    upstream_skill_md: str,
    pitfalls_md: str,
    exemplars_md: str = "",
    stdlib_index: Mapping[str, Any] | None = None,
    diagnostics_map: Sequence[Mapping[str, str]] = DEFAULT_DIAGNOSTICS_MAP,
    compiler_sha256: str = "",
    verify_with_compiler: bool = False,
    blood_bin: str = "blood",
    runner: CommandRunner = default_command_runner,
    fail_on_snippet_error: bool = True,
) -> ToolchainPack:
    """Compile and atomically write an immutable, SHA-256-locked Toolchain Pack."""
    skills = compile_skill_tiers(
        blood_version=blood_version,
        upstream_skill_md=upstream_skill_md,
        pitfalls_md=pitfalls_md,
        exemplars_md=exemplars_md,
    )
    snippet_checks: tuple[SnippetCheckResult, ...] = ()
    if verify_with_compiler:
        snippet_checks = verify_snippets(
            {f"skills/{tier}.md": text for tier, text in skills.items()},
            blood_version=blood_version,
            blood_bin=blood_bin,
            supports_frozen=capabilities.supports_frozen,
            runner=runner,
        )
        failed = [item for item in snippet_checks if not item.passed]
        if failed and fail_on_snippet_error:
            details = "; ".join(f"{f.source_file}#{f.snippet_index}: {f.message}" for f in failed)
            raise RuntimeError(f"pack snippet verification failed: {details}")

    index_payload = unfreeze_value(stdlib_index or {})
    diag_payload = tuple(dict(entry) for entry in diagnostics_map)
    skill_hashes = {tier: sha256_bytes(text.encode("utf-8")) for tier, text in skills.items()}
    skill_tokens = {tier: estimate_tokens(text) for tier, text in skills.items()}
    pack_sha = _compute_pack_sha256(
        blood_version=blood_version,
        compiler_sha256=compiler_sha256,
        capabilities=capabilities,
        skills=skills,
        stdlib_index=index_payload,
        diagnostics_map=diag_payload,
        snippet_checks=snippet_checks,
    )

    pack = ToolchainPack(
        schema=PACK_SCHEMA,
        blood_version=blood_version,
        compiler_sha256=compiler_sha256,
        pack_sha256=pack_sha,
        capabilities=capabilities,
        skills=skills,
        skill_sha256=skill_hashes,
        skill_token_estimates=skill_tokens,
        stdlib_index=index_payload,
        diagnostics_map=diag_payload,
        snippet_checks=snippet_checks,
    )

    skills_dir = out_dir / "skills"
    skills_dir.mkdir(parents=True, exist_ok=True)
    for tier, text in skills.items():
        atomic_write_text(skills_dir / f"{tier}.md", text)
    atomic_write_text(
        out_dir / "stdlib_index.json",
        json.dumps(index_payload, indent=2, sort_keys=True) + "\n",
    )
    atomic_write_text(
        out_dir / "diagnostics_map.json",
        json.dumps(list(diag_payload), indent=2, sort_keys=True) + "\n",
    )
    atomic_write_text(
        out_dir / "manifest.json",
        json.dumps(pack.to_manifest_dict(), indent=2, sort_keys=True) + "\n",
    )
    return pack


def load_pack(pack_dir: Path) -> ToolchainPack:
    """Load and hash-verify an immutable Toolchain Pack directory from disk."""
    manifest_path = pack_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"pack manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema") != PACK_SCHEMA:
        raise ValueError(f"unsupported pack schema: {manifest.get('schema')!r}")

    declared_pack_sha = manifest.get("pack_sha256")
    if not isinstance(declared_pack_sha, str) or len(declared_pack_sha) != 64:
        raise ValueError("manifest missing valid 64-char pack_sha256")

    declared_skill_hashes = manifest.get("skill_sha256")
    if not isinstance(declared_skill_hashes, dict):
        raise ValueError("manifest missing skill_sha256 mapping")

    caps = CliCapabilities.from_dict(manifest["capabilities"])
    skills: dict[str, str] = {}
    skill_hashes: dict[str, str] = {}
    skill_tokens: dict[str, int] = {}
    for tier in SKILL_TIERS:
        skill_path = pack_dir / "skills" / f"{tier}.md"
        if not skill_path.is_file():
            raise FileNotFoundError(f"missing skill card: {skill_path}")
        expected_hash = declared_skill_hashes.get(tier)
        if not isinstance(expected_hash, str) or len(expected_hash) != 64:
            raise ValueError(f"manifest missing valid skill_sha256 for tier: {tier}")
        content = skill_path.read_text(encoding="utf-8")
        actual_hash = sha256_bytes(content.encode("utf-8"))
        if actual_hash != expected_hash:
            raise ValueError(
                f"skill card hash mismatch for {tier}: {actual_hash} != {expected_hash}"
            )
        skills[tier] = content
        skill_hashes[tier] = actual_hash
        skill_tokens[tier] = estimate_tokens(content)

    stdlib_path = pack_dir / "stdlib_index.json"
    if not stdlib_path.is_file():
        raise FileNotFoundError(f"missing stdlib_index.json: {stdlib_path}")
    stdlib_index = json.loads(stdlib_path.read_text(encoding="utf-8"))

    diag_path = pack_dir / "diagnostics_map.json"
    if not diag_path.is_file():
        raise FileNotFoundError(f"missing diagnostics_map.json: {diag_path}")
    diagnostics_map = load_diagnostics_map(diag_path)

    snippet_checks = tuple(
        SnippetCheckResult(
            source_file=str(s["source_file"]),
            snippet_index=int(s["snippet_index"]),
            passed=bool(s["passed"]),
            message=str(s.get("message", "")),
        )
        for s in manifest.get("snippet_checks", [])
    )

    recomputed = _compute_pack_sha256(
        blood_version=str(manifest["blood_version"]),
        compiler_sha256=str(manifest.get("compiler_sha256", "")),
        capabilities=caps,
        skills=skills,
        stdlib_index=stdlib_index,
        diagnostics_map=diagnostics_map,
        snippet_checks=snippet_checks,
    )
    if declared_pack_sha != recomputed:
        raise ValueError(f"pack_sha256 mismatch: {recomputed} != {declared_pack_sha}")

    return ToolchainPack(
        schema=PACK_SCHEMA,
        blood_version=str(manifest["blood_version"]),
        compiler_sha256=str(manifest.get("compiler_sha256", "")),
        pack_sha256=recomputed,
        capabilities=caps,
        skills=skills,
        skill_sha256=skill_hashes,
        skill_token_estimates=skill_tokens,
        stdlib_index=stdlib_index,
        diagnostics_map=diagnostics_map,
        snippet_checks=snippet_checks,
    )


def diff_packs(old_pack: ToolchainPack, new_pack: ToolchainPack) -> PackDiffReport:
    """Compute CLI flag, stdlib symbol, and snippet compatibility deltas between two packs."""
    old_caps = old_pack.capabilities.to_dict()
    new_caps = new_pack.capabilities.to_dict()
    flag_keys = sorted(
        k
        for k in set(old_caps) | set(new_caps)
        if isinstance(new_caps.get(k, old_caps.get(k)), bool)
    )
    added_flags = tuple(k for k in flag_keys if new_caps.get(k) and not old_caps.get(k))
    removed_flags = tuple(k for k in flag_keys if old_caps.get(k) and not new_caps.get(k))

    old_syms = old_pack.stdlib_index.get("symbols", {})
    new_syms = new_pack.stdlib_index.get("symbols", {})
    added_syms = tuple(sorted(set(new_syms) - set(old_syms)))
    removed_syms = tuple(sorted(set(old_syms) - set(new_syms)))
    changed_syms = tuple(
        sorted(k for k in set(old_syms) & set(new_syms) if old_syms[k] != new_syms[k])
    )
    failed_snippets = tuple(s for s in new_pack.snippet_checks if not s.passed)

    return PackDiffReport(
        from_version=old_pack.blood_version,
        to_version=new_pack.blood_version,
        added_flags=added_flags,
        removed_flags=removed_flags,
        added_stdlib_symbols=added_syms,
        removed_stdlib_symbols=removed_syms,
        changed_stdlib_symbols=changed_syms,
        failed_snippets=failed_snippets,
        canary_passed=None,
        canary_notes=(),
    )


def upgrade_dry_run(
    *,
    old_pack: ToolchainPack,
    new_pack: ToolchainPack,
    canary_workspace: Path | None = None,
    blood_bin: str = "blood",
    runner: CommandRunner = default_command_runner,
    timeout_s: float = 30.0,
) -> PackDiffReport:
    """Diff two packs and optionally dry-run blood rewrite + check on a canary workspace."""
    base_diff = diff_packs(old_pack, new_pack)
    if canary_workspace is None:
        return base_diff

    notes: list[str] = []
    with tempfile.TemporaryDirectory(prefix="blood_upgrade_canary_") as tmp:
        tmp_path = Path(tmp)
        staged = tmp_path / "ws"
        cache_dir = tmp_path / "cache"
        cache_dir.mkdir()
        shutil.copytree(
            canary_workspace,
            staged,
            ignore=shutil.ignore_patterns(".git", ".blood", ".blood-cache", "target"),
        )
        pkg_path = staged / "package.blood"
        if pkg_path.is_file():
            pkg_text = pkg_path.read_text(encoding="utf-8")
            new_lines: list[str] = []
            replaced = False
            for raw_line in pkg_text.splitlines(keepends=True):
                if not replaced and not raw_line.lstrip().startswith("//"):
                    updated = re.sub(
                        r'(toolchain\s*:\s*")([^"]+)(")',
                        rf"\g<1>{new_pack.blood_version}\g<3>",
                        raw_line,
                        count=1,
                    )
                    if updated != raw_line:
                        replaced = True
                        raw_line = updated
                new_lines.append(raw_line)
            bumped = "".join(new_lines)
            if bumped != pkg_text:
                pkg_path.write_text(bumped, encoding="utf-8")
                notes.append(
                    f"staged copy bumped package.blood toolchain -> {new_pack.blood_version}"
                )

        env = offline_blood_env(cache_dir)
        rewrite_ok = True
        if new_pack.capabilities.has_rewrite:
            rc_rw, out_rw, err_rw = runner(
                [
                    blood_bin,
                    "rewrite",
                    "--from",
                    old_pack.blood_version,
                    "--to",
                    new_pack.blood_version,
                ],
                staged,
                env,
                timeout_s,
            )
            rewrite_ok = rc_rw == 0
            notes.append(f"rewrite exit={rc_rw}: {(out_rw or err_rw).strip()[:200]}")

        cmd = [blood_bin]
        if new_pack.capabilities.supports_frozen:
            cmd.append("--frozen")
        cmd.append("check")
        rc_chk, out_chk, err_chk = runner(cmd, staged, env, timeout_s)
        canary_passed = rewrite_ok and (rc_chk == 0)
        if rc_chk != 0:
            notes.append(
                f"canary check failed (exit={rc_chk}): {(err_chk or out_chk).strip()[:200]}"
            )
        elif not rewrite_ok:
            notes.append("canary check passed, but blood rewrite exited non-zero")
        else:
            notes.append("canary check passed cleanly")

    return PackDiffReport(
        from_version=base_diff.from_version,
        to_version=base_diff.to_version,
        added_flags=base_diff.added_flags,
        removed_flags=base_diff.removed_flags,
        added_stdlib_symbols=base_diff.added_stdlib_symbols,
        removed_stdlib_symbols=base_diff.removed_stdlib_symbols,
        changed_stdlib_symbols=base_diff.changed_stdlib_symbols,
        failed_snippets=base_diff.failed_snippets,
        canary_passed=canary_passed,
        canary_notes=tuple(notes),
    )
