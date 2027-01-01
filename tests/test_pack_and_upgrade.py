from __future__ import annotations

from pathlib import Path

import pytest

from blood_agent_harness.models import SKILL_TIERS, CliCapabilities
from blood_agent_harness.pack import (
    build_pack,
    compile_skill_tiers,
    diff_packs,
    estimate_tokens,
    extract_blood_snippets,
    load_pack,
    probe_compiler,
    upgrade_dry_run,
)


def _fake_runner_for_version(version: str, *, fail_snippet_token: str = ""):
    def runner(cmd: list[str], cwd: Path | None, env: dict[str, str], timeout_s: float):
        assert env.get("BLOOD_OFFLINE") == "1"
        assert env.get("BLOOD_TOOLCHAIN") == "local"
        assert env.get("BLOOD_TOOLCHAIN_AUTO") == "0"
        if cmd[1:] == ["--version"]:
            return 0, f"blood {version} (abc1234)\n", ""
        if cmd[1:] == ["--help"]:
            extra = "  verify  Model checker\n  rewrite  Migrate\n" if version >= "0.0.26" else ""
            return 0, f"Usage: blood [--frozen] <cmd>\n  check\n  lint\n  test\n{extra}", ""
        if cmd[1:] == ["lint", "--help"]:
            flag = "--json" if version >= "0.0.26" else ""
            return 0, f"Options: {flag}\n", ""
        if cmd[1:] == ["test", "--help"]:
            return 0, "Options: --engine <vm|native> --skip-tag <tag> --release\n", ""
        if "check" in cmd and cwd is not None:
            snip = cwd / "snippet.blood"
            if (
                snip.is_file()
                and fail_snippet_token
                and fail_snippet_token in snip.read_text(encoding="utf-8")
            ):
                return 1, "", "snippet.blood:3:1: error: removed syntax in new version"
            return 0, "ok\n", ""
        if "rewrite" in cmd:
            return 0, "rewrote 0 files\n", ""
        return 0, "", ""

    return runner


def test_probe_compiler_detects_version_and_cli_flags() -> None:
    caps_25 = probe_compiler("blood", runner=_fake_runner_for_version("0.0.25"))
    assert caps_25.semver == "0.0.25"
    assert (
        caps_25.has_check and caps_25.has_lint and caps_25.has_vm_test and caps_25.supports_frozen
    )
    assert not caps_25.has_lint_json
    assert not caps_25.has_rewrite

    caps_26 = probe_compiler("blood", runner=_fake_runner_for_version("0.0.26"))
    assert caps_26.semver == "0.0.26"
    assert caps_26.has_lint_json is True
    assert caps_26.has_verify is True
    assert caps_26.has_rewrite is True


def test_build_and_load_pack_with_self_testing_snippets(tmp_path: Path) -> None:
    caps = probe_compiler("blood", runner=_fake_runner_for_version("0.0.25"))
    exemplars = "```blood\npriv fn ok(x: u64) -> u64 { x + 1 }\n```\n"
    assert len(extract_blood_snippets(exemplars)) == 1

    pack_dir = tmp_path / "blood-0.0.25"
    built = build_pack(
        out_dir=pack_dir,
        blood_version="0.0.25",
        capabilities=caps,
        upstream_skill_md="Run `blood --frozen check` first.",
        pitfalls_md="Never use `&mut`.",
        exemplars_md=exemplars,
        stdlib_index={"symbols": {"std.num.min": "fn(u64, u64) -> u64"}},
        verify_with_compiler=True,
        runner=_fake_runner_for_version("0.0.25"),
    )
    loaded = load_pack(pack_dir)
    assert loaded.pack_sha256 == built.pack_sha256
    assert loaded.snippet_checks and all(s.passed for s in loaded.snippet_checks)

    # Deep-frozen pack rejects in-place mutation
    with pytest.raises(TypeError):
        loaded.skills["micro"] = "mutated"  # type: ignore[index]

    # Tampering with a skill file or clearing manifest hashes fails closed
    manifest_path = pack_dir / "manifest.json"
    import json

    raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw_manifest["pack_sha256"] = ""
    manifest_path.write_text(json.dumps(raw_manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="pack_sha256"):
        load_pack(pack_dir)


def test_offline_env_strips_secret_env_vars(monkeypatch) -> None:
    from blood_agent_harness.pack import offline_blood_env

    monkeypatch.setenv("OPENAI_API_KEY", "dummy-openai-token")
    monkeypatch.setenv("CUSTOM_GATEWAY_TOKEN", "dummy-gateway-token")
    env = offline_blood_env()
    assert env["BLOOD_OFFLINE"] == "1"
    assert env["BLOOD_TOOLCHAIN"] == "local"
    assert env["BLOOD_TOOLCHAIN_AUTO"] == "0"
    assert "OPENAI_API_KEY" not in env
    assert "CUSTOM_GATEWAY_TOKEN" not in env


def test_build_pack_fails_closed_when_snippet_breaks_on_upgrade(tmp_path: Path) -> None:
    caps_26 = probe_compiler("blood", runner=_fake_runner_for_version("0.0.26"))
    with pytest.raises(RuntimeError, match="pack snippet verification failed"):
        build_pack(
            out_dir=tmp_path / "broken-0.0.26",
            blood_version="0.0.26",
            capabilities=caps_26,
            upstream_skill_md="Use check.",
            pitfalls_md="Pitfalls.",
            exemplars_md="```blood\npriv fn legacy_syntax() {}\n```\n",
            verify_with_compiler=True,
            runner=_fake_runner_for_version("0.0.26", fail_snippet_token="legacy_syntax"),
        )


def test_pack_upgrade_diff_and_canary(tmp_path: Path) -> None:
    c25 = CliCapabilities(
        "blood 0.0.25", "0.0.25", True, True, False, True, True, False, False, True
    )
    c26 = CliCapabilities("blood 0.0.26", "0.0.26", True, True, True, True, True, True, True, True)

    p25 = build_pack(
        out_dir=tmp_path / "p25",
        blood_version="0.0.25",
        capabilities=c25,
        upstream_skill_md="v25",
        pitfalls_md="pitfalls",
        stdlib_index={"symbols": {"std.a": "v1", "std.old": "v1"}},
    )
    p26 = build_pack(
        out_dir=tmp_path / "p26",
        blood_version="0.0.26",
        capabilities=c26,
        upstream_skill_md="v26",
        pitfalls_md="pitfalls",
        stdlib_index={"symbols": {"std.a": "v2", "std.new": "v1"}},
    )
    diff = diff_packs(p25, p26)
    assert "has_lint_json" in diff.added_flags
    assert "has_rewrite" in diff.added_flags
    assert diff.added_stdlib_symbols == ("std.new",)
    assert diff.removed_stdlib_symbols == ("std.old",)
    assert diff.changed_stdlib_symbols == ("std.a",)

    canary = tmp_path / "canary"
    canary.mkdir()
    orig_pkg = (
        '// comment mentioning toolchain: "0.0.25"\n'
        'Package {\n  name: "canary"\n  version: "0.1.0"\n  toolchain: "0.0.25"\n  caps: []\n}\n'
    )
    (canary / "package.blood").write_text(orig_pkg, encoding="utf-8")
    seen_canary_envs: list[tuple[Path | None, dict[str, str], str]] = []

    def tracking_runner(cmd: list[str], cwd: Path | None, env: dict[str, str], timeout_s: float):
        pkg_text = (cwd / "package.blood").read_text(encoding="utf-8") if cwd else ""
        seen_canary_envs.append((cwd, dict(env), pkg_text))
        return 0, "0 files would change.", ""

    report = upgrade_dry_run(
        old_pack=p25,
        new_pack=p26,
        canary_workspace=canary,
        runner=tracking_runner,
    )
    assert report.canary_passed is True
    assert any("rewrite exit=0" in note for note in report.canary_notes)
    # Source canary package.blood stays completely untouched
    assert (canary / "package.blood").read_text(encoding="utf-8") == orig_pkg
    assert seen_canary_envs
    staged_cwd, staged_env, staged_pkg = seen_canary_envs[0]
    assert staged_cwd != canary
    assert '  toolchain: "0.0.26"' in staged_pkg
    assert Path(staged_env["BLOOD_CACHE_DIR"]).parent != staged_cwd


def test_compiler_lookup_and_flag_injection_guard(tmp_path: Path) -> None:
    from blood_agent_harness.pack import extract_stdlib_from_compiler, reject_flag_injection
    from blood_agent_harness.runner import CompilerLookupTool

    with pytest.raises(ValueError, match="must not start with '-'"):
        reject_flag_injection("--evil-flag", field_name="symbol")

    def fake_introspect(cmd: list[str], cwd: Path | None, env: dict[str, str], timeout_s: float):
        if "map" in cmd:
            return (
                0,
                "std.num.min fn(a: u64, b: u64) -> u64\nstd.text.join fn(Vec<str>, str) -> str\n",
                "",
            )
        if "guide" in cmd:
            return 0, "Blood std guide summary\n", ""
        if "show" in cmd:
            return 0, "pub fn min(a: u64, b: u64) -> u64\n", ""
        return 0, "", ""

    extracted = extract_stdlib_from_compiler(
        "blood", blood_version="0.0.26", runner=fake_introspect
    )
    assert "std.num.min" in extracted["symbols"]
    assert "Blood std guide" in extracted["guide_std_excerpt"]

    c26 = CliCapabilities(
        "blood 0.0.26",
        "0.0.26",
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        True,
        has_json_global=True,
        has_read_only_store=True,
        has_all_errors=True,
        has_guide=True,
        has_map=True,
        has_show=True,
        has_test_timeout=True,
    )
    pack = build_pack(
        out_dir=tmp_path / "p26_lkp",
        blood_version="0.0.26",
        capabilities=c26,
        upstream_skill_md="v26",
        pitfalls_md="pitfalls",
        stdlib_index=extracted,
    )
    tool = CompilerLookupTool(pack, runner=fake_introspect)
    assert "std.num.min" in tool.map_signatures("std.num.*")
    assert "pub fn min" in tool.show_symbol("std.num.min")
    assert "Blood std guide" in tool.guide_topic("std")
    with pytest.raises(ValueError, match="must not start with '-'"):
        tool.show_symbol("--db")
    with pytest.raises(ValueError, match="must not start with '-'"):
        tool.map_signatures(" --evil")
    with pytest.raises(ValueError, match="cannot be empty"):
        tool.guide_topic("   ")

    # Offline fallback: fnmatch wildcard `std.*min*` and offline `guide("std")`
    c_offline = CliCapabilities(
        "blood 0.0.25", "0.0.25", True, True, False, True, True, False, False, True
    )
    pack_offline = build_pack(
        out_dir=tmp_path / "p25_offline",
        blood_version="0.0.25",
        capabilities=c_offline,
        upstream_skill_md="v25",
        pitfalls_md="pitfalls",
        stdlib_index=extracted,
    )
    offline_tool = CompilerLookupTool(pack_offline)
    assert "std.num.min" in offline_tool.map_signatures("std.*min*")
    assert "std.num.min" in offline_tool.show_symbol("std.num.min")
    assert "Blood std guide" in offline_tool.guide_topic("std")

    # 0.0.26 pack with has_map/has_show/has_guide=True must ALSO fall back offline on rc=127
    # or "no Blood workspace or package found"
    def missing_bin_runner(cmd, cwd, env, timeout_s):
        return 127, "", "executable not found: blood"

    def no_workspace_runner(cmd, cwd, env, timeout_s):
        return 1, "", "error: no Blood workspace or package found in /tmp"

    for fb_runner in (missing_bin_runner, no_workspace_runner):
        fb_tool = CompilerLookupTool(pack, runner=fb_runner)
        assert "std.num.min" in fb_tool.map_signatures("std.num.*")
        assert "std.num.min" in fb_tool.show_symbol("std.num.min")
        assert "Blood std guide" in fb_tool.guide_topic("std")


def test_probe_compiler_does_not_conflate_format_or_prose_and_extract_fails_closed(
    tmp_path: Path,
) -> None:
    from blood_agent_harness.pack import extract_stdlib_from_compiler

    def runner_with_format(cmd: list[str], cwd: Path | None, env: dict[str, str], timeout_s: float):
        if cmd[1:] == ["--version"]:
            return 0, "blood 0.0.25", ""
        if cmd[1:] == ["--help"]:
            return (
                0,
                "Usage: blood [--format json] <cmd>\n"
                "Commands:\n"
                "  check   Show diagnostics and map errors\n"
                "  lint    Lint code\n"
                "  test    Run tests\n",
                "",
            )
        if cmd[1:] == ["check", "--help"]:
            return 0, "Usage: blood check [--all-errors]\n", ""
        if cmd[1:] == ["lint", "--help"]:
            return 0, "Usage: blood lint\n", ""
        if cmd[1:] == ["test", "--help"]:
            return 0, "Usage: blood test --engine <vm|native> --timeout <secs>\n", ""
        return 1, "", "unexpected"

    caps = probe_compiler("blood", runner=runner_with_format)
    assert caps.has_json_global is False
    assert caps.has_lint_json is False
    assert caps.has_show is False
    assert caps.has_map is False
    assert caps.has_guide is False
    assert caps.has_all_errors is True
    assert caps.has_test_timeout is True

    # extract_stdlib_from_compiler strips ANSI and fails closed on non-zero exit
    def ansi_runner(cmd: list[str], cwd: Path | None, env: dict[str, str], timeout_s: float):
        if "map" in cmd:
            return 0, "\x1b[32mstd.num.min fn(a: u64, b: u64) -> u64\x1b[0m\n", ""
        if "guide" in cmd:
            return 0, "\x1b[1mGuide std\x1b[0m\n", ""
        return 1, "", "boom"

    out = extract_stdlib_from_compiler("blood", read_only_store=True, runner=ansi_runner)
    assert out["symbols"]["std.num.min"] == "fn(a: u64, b: u64) -> u64"
    assert out["guide_std_excerpt"] == "Guide std"

    def failing_runner(cmd: list[str], cwd: Path | None, env: dict[str, str], timeout_s: float):
        return 1, "", "map failed"

    with pytest.raises(RuntimeError, match="failed to extract stdlib"):
        extract_stdlib_from_compiler("blood", runner=failing_runner)


def test_default_command_runner_kills_process_group_and_handles_permission_error(
    tmp_path: Path,
) -> None:
    import sys

    from blood_agent_harness.pack import default_command_runner

    non_exec = tmp_path / "not_executable"
    non_exec.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
    non_exec.chmod(0o644)
    rc_perm, _, err_perm = default_command_runner([str(non_exec)], None, {}, 5.0)
    assert rc_perm == 126
    assert "not runnable" in err_perm

    # Spawn a python parent that spawns a sleeping child; timeout must kill the group cleanly
    child_code = (
        "import subprocess, sys, time; "
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
        "time.sleep(30)"
    )
    rc_to, _, err_to = default_command_runner([sys.executable, "-c", child_code], None, {}, 0.3)
    assert rc_to == 124
    assert "timed out" in err_to


@pytest.mark.parametrize("version", ["0.0.25", "0.0.26", "0.0.27", "0.0.28", "0.0.30"])
def test_shipped_skills_match_sources_and_verified_examples(version: str) -> None:
    root = Path(__file__).resolve().parents[1]
    source = root / "pack_sources" / version
    pack = load_pack(root / "packs" / f"blood-{version}")
    cards = compile_skill_tiers(
        blood_version=version,
        upstream_skill_md=(source / "upstream_skill.md").read_text(encoding="utf-8"),
        pitfalls_md=(source / "pitfalls.md").read_text(encoding="utf-8"),
        exemplars_md=(source / "exemplars.md").read_text(encoding="utf-8"),
    )
    assert pack.blood_version == version
    for tier, card in cards.items():
        assert pack.skill_for_tier(tier) == card
        assert estimate_tokens(card) <= SKILL_TIERS[tier]
    compact = extract_blood_snippets(cards["compact"])
    assert compact
    assert cards["compact"].count("```") == 2 * len(compact)
    assert set(compact) <= set(extract_blood_snippets(cards["full"]))
    expected = [
        (f"skills/{tier}.md", index)
        for tier, card in sorted(cards.items())
        for index, _ in enumerate(extract_blood_snippets(card), 1)
    ]
    assert [(s.source_file, s.snippet_index) for s in pack.snippet_checks] == expected
    assert all(s.passed for s in pack.snippet_checks)


def test_shipped_026_to_027_pack_diff_is_clean() -> None:
    root = Path(__file__).resolve().parents[1]
    p26 = load_pack(root / "packs" / "blood-0.0.26")
    p27 = load_pack(root / "packs" / "blood-0.0.27")
    diff = diff_packs(p26, p27)
    assert diff.from_version == "0.0.26"
    assert diff.to_version == "0.0.27"
    assert not diff.failed_snippets
    assert "std.Box.into_inner" in diff.added_stdlib_symbols
    assert "std.sys.win_join_wide_path" in diff.removed_stdlib_symbols


def test_shipped_027_to_028_pack_diff_is_clean() -> None:
    root = Path(__file__).resolve().parents[1]
    p27 = load_pack(root / "packs" / "blood-0.0.27")
    p28 = load_pack(root / "packs" / "blood-0.0.28")
    diff = diff_packs(p27, p28)
    assert diff.from_version == "0.0.27"
    assert diff.to_version == "0.0.28"
    assert not diff.failed_snippets
    assert not diff.removed_stdlib_symbols


def test_shipped_028_to_030_pack_diff_is_clean() -> None:
    root = Path(__file__).resolve().parents[1]
    p28 = load_pack(root / "packs" / "blood-0.0.28")
    p30 = load_pack(root / "packs" / "blood-0.0.30")
    diff = diff_packs(p28, p30)
    assert diff.from_version == "0.0.28"
    assert diff.to_version == "0.0.30"
    assert not diff.failed_snippets
    assert "std.Vec.sorted_by_key" in diff.added_stdlib_symbols
    assert "std.url.QueryParams" in diff.added_stdlib_symbols
    assert "std.rt.hot_slot_claim" in diff.removed_stdlib_symbols
