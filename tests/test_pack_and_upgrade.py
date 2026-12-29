from __future__ import annotations

from pathlib import Path

import pytest

from blood_agent_harness.models import CliCapabilities
from blood_agent_harness.pack import (
    build_pack,
    diff_packs,
    extract_blood_snippets,
    load_pack,
    probe_compiler,
    upgrade_dry_run,
)


def _fake_runner_for_version(version: str, *, fail_snippet_token: str = ""):
    def runner(cmd: list[str], cwd: Path | None, env: dict[str, str], timeout_s: float):
        assert env.get("BLOOD_OFFLINE") == "1"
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
    report = upgrade_dry_run(
        old_pack=p25,
        new_pack=p26,
        canary_workspace=canary,
        runner=_fake_runner_for_version("0.0.26"),
    )
    assert report.canary_passed is True
    assert any("rewrite exit=0" in note for note in report.canary_notes)
