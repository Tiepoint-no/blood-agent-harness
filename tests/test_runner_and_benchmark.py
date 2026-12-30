from __future__ import annotations

import json
from pathlib import Path

from blood_agent_harness.benchmark import load_tasks, summarize_attempts, verify_task_integrity
from blood_agent_harness.cli import main as cli_main
from blood_agent_harness.models import CliCapabilities
from blood_agent_harness.pack import build_pack
from blood_agent_harness.runner import BloodVerificationRunner, RepairLoop


def _make_pack(tmp_path: Path):
    caps = CliCapabilities(
        version_line="blood 0.0.25",
        semver="0.0.25",
        has_check=True,
        has_lint=True,
        has_lint_json=False,
        has_vm_test=True,
        has_native_test=True,
        has_verify=True,
        has_rewrite=False,
        supports_frozen=True,
    )
    return build_pack(
        out_dir=tmp_path / "pack-0.0.25",
        blood_version="0.0.25",
        capabilities=caps,
        upstream_skill_md="Run check and vm test.",
        pitfalls_md="Never use `&mut` or bare `Some()`.",
    )


def _fake_blood_verifier_runner(
    cmd: list[str], cwd: Path | None, env: dict[str, str], timeout_s: float
):
    assert cwd is not None
    # Inspect editable files in cwd to simulate real compiler + VM test behavior
    sources = {p.name: p.read_text(encoding="utf-8") for p in cwd.glob("*.blood")}
    joined = "\n".join(sources.values())
    if "check" in cmd:
        if "&mut" in joined:
            return 1, "", "parser.blood:6:12: error[E100]: unexpected `&mut` in parameter"
        return 0, "check ok\n", ""
    if "lint" in cmd:
        return 0, "lint ok\n", ""
    if "test" in cmd or "verify" in cmd:
        if "parser.blood" in sources:
            if (
                "noncanonical_size" in sources["parser.blood"]
                and 'line.contains("\\r")' in sources["parser.blood"]
            ):
                return 0, "1 test passed\n", ""
            return 1, "", "parser_tests.blood:5:5: error: assertion failed on noncanonical_size"
        if "validator.blood" in sources:
            if "Set.new<str>()" in sources["validator.blood"]:
                return 0, "1 test passed\n", ""
            return 1, "", "validator_tests.blood:6:5: error: duplicate not rejected"
        if "log_state.blood" in sources:
            if "state.rev + 1" in sources["log_state.blood"]:
                return 0, "1 test passed\n", ""
            return 1, "", "log_state_tests.blood:6:5: error: revision decremented"
        if "closure.blood" in sources:
            if "size_mismatch" in sources["closure.blood"]:
                return 0, "1 test passed\n", ""
            return 1, "", "closure_tests.blood:7:5: error: closure mismatch"
    return 0, "", ""


class _ScriptedModelClient:
    def __init__(self, responses: list[str]) -> None:
        self.model_name = "fake-local-coder"
        self._responses = list(responses)
        self.seen_messages: list[list[dict[str, str]]] = []

    def complete(self, messages: list[dict[str, str]]) -> str:
        self.seen_messages.append([dict(m) for m in messages])
        return self._responses.pop(0)


def test_seed_tasks_pass_integrity_gate_against_committed_pack() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    from blood_agent_harness.pack import load_pack

    pack = load_pack(repo_root / "packs" / "blood-0.0.25")
    tasks = load_tasks(repo_root / "benchmarks" / "seed")
    assert len(tasks) == 4
    verifier = BloodVerificationRunner(pack, runner=_fake_blood_verifier_runner)
    for task in tasks:
        res = verify_task_integrity(task, verifier)
        assert res.valid, f"Integrity gate failed for {task.task_id}: {res}"
        assert res.baseline_failed is True
        assert res.reference_passed is True


def test_verifier_fails_closed_on_missing_capability_or_empty_stage_plan(tmp_path: Path) -> None:
    # Pack with has_verify=False must fail closed if run_verify=True
    caps_no_verify = CliCapabilities(
        "blood 0.0.25", "0.0.25", True, True, False, True, True, False, False, True
    )
    pack_nv = build_pack(
        out_dir=tmp_path / "p_nv",
        blood_version="0.0.25",
        capabilities=caps_no_verify,
        upstream_skill_md="x",
        pitfalls_md="y",
    )
    ws = tmp_path / "ws_nv"
    ws.mkdir()
    pkg = 'Package { name: "t" version: "0.1.0" toolchain: "0.0.25" caps: [] }\n'
    (ws / "package.blood").write_text(pkg, encoding="utf-8")
    rep = BloodVerificationRunner(pack_nv, runner=_fake_blood_verifier_runner).verify_workspace(
        ws, baseline_package_text=pkg, allowed_caps=(), run_verify=True
    )
    assert not rep.passed
    assert rep.failed_stage == "verify"
    assert rep.stages[0].skipped is True

    # Empty stage plan must fail closed
    caps_empty = CliCapabilities(
        "blood 0.0.25", "0.0.25", False, False, False, False, False, False, False, True
    )
    pack_empty = build_pack(
        out_dir=tmp_path / "p_empty",
        blood_version="0.0.25",
        capabilities=caps_empty,
        upstream_skill_md="x",
        pitfalls_md="y",
    )
    rep_empty = BloodVerificationRunner(
        pack_empty, runner=_fake_blood_verifier_runner
    ).verify_workspace(ws, baseline_package_text=pkg, allowed_caps=())
    assert not rep_empty.passed
    assert rep_empty.failed_stage == "stage_plan"

    # Missing baseline_package_text still enforces allowed_caps on workspace package.blood
    (ws / "package.blood").write_text(pkg.replace("caps: []", "caps: [.Net]"), encoding="utf-8")
    rep_nobase = BloodVerificationRunner(
        pack_nv, runner=_fake_blood_verifier_runner
    ).verify_workspace(ws, baseline_package_text=None, allowed_caps=())
    assert not rep_nobase.passed
    assert rep_nobase.failed_stage == "capability_guard"


def test_repair_loop_recovers_from_syntax_and_tracks_4_buckets(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path)
    seed_dir = Path(__file__).resolve().parents[1] / "benchmarks" / "seed"
    task = [t for t in load_tasks(seed_dir) if t.task_id == "blood_a01_canonical_table"][0]
    verifier = BloodVerificationRunner(pack, runner=_fake_blood_verifier_runner)

    turn1_bad_format = "Here is an explanation with no file fence."
    turn2_rust_transfer = (
        "```blood file=parser.blood\n"
        "namespace canonical_table\n"
        "priv fn broken(x: &mut str) {}\n"
        "```\n"
    )
    turn3_passing = f"```blood file=parser.blood\n{task.reference_files['parser.blood']}\n```\n"
    client = _ScriptedModelClient([turn1_bad_format, turn2_rust_transfer, turn3_passing])
    loop = RepairLoop(
        pack=pack, verifier=verifier, client=client, skill_tier="compact", max_turns=4
    )

    outcome = loop.run_task(task, tmp_path / "work")
    assert outcome.passed is True
    assert outcome.turns_used == 3
    assert [a.failure_bucket for a in outcome.attempts] == [
        "format_or_protocol",
        "compiler_or_effect_or_cap",
        "none",
    ]
    # System prompt prefix stays identical across all turns for vLLM APC cache hits
    sys_prompts = {msgs[0]["content"] for msgs in client.seen_messages}
    assert len(sys_prompts) == 1
    # Turn 3 prompt received the compressed negative-transfer hint from turn 2
    assert "call-site `mut name`" in client.seen_messages[2][-1]["content"]

    summary = summarize_attempts(outcome.attempts)
    assert summary.total_tasks == 1
    assert summary.pass_at_1 == 0
    assert summary.pass_at_k == 1
    assert summary.mean_turns_on_pass == 3.0


def test_verifier_blocks_protected_file_tamper_and_cap_widening(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path)
    verifier = BloodVerificationRunner(pack, runner=_fake_blood_verifier_runner)
    ws = tmp_path / "ws"
    ws.mkdir()
    base_pkg = 'Package {\n name: "t"\n version: "0.1.0"\n toolchain: "0.0.25"\n caps: []\n}\n'
    (ws / "package.blood").write_text(base_pkg, encoding="utf-8")
    (ws / "tests.blood").write_text("assert false\n", encoding="utf-8")

    # Protected file tamper check
    from blood_agent_harness.runner import snapshot_file_hashes

    hashes = snapshot_file_hashes(ws, ("tests.blood",))
    (ws / "tests.blood").write_text("assert true\n", encoding="utf-8")
    tamper_report = verifier.verify_workspace(
        ws, baseline_package_text=base_pkg, protected_hashes=hashes
    )
    assert not tamper_report.passed
    assert tamper_report.failure_bucket == "format_or_protocol"
    assert tamper_report.tampered_files == ("tests.blood",)

    # Restore protected file, then attempt disallowed capability widening
    (ws / "tests.blood").write_text("assert false\n", encoding="utf-8")
    (ws / "package.blood").write_text(
        base_pkg.replace("caps: []", "caps: [.Net]"), encoding="utf-8"
    )
    cap_report = verifier.verify_workspace(
        ws,
        baseline_package_text=base_pkg,
        allowed_caps=(),
        protected_hashes=hashes,
    )
    assert not cap_report.passed
    assert cap_report.failure_bucket == "compiler_or_effect_or_cap"
    assert cap_report.failed_stage == "capability_guard"


def test_cli_pack_build_and_upgrade(tmp_path: Path, capsys) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    src_25 = repo_root / "pack_sources" / "0.0.25"
    out_25 = tmp_path / "packs" / "blood-0.0.25"
    out_26 = tmp_path / "packs" / "blood-0.0.26"

    rc = cli_main(
        [
            "pack-build",
            "--version",
            "0.0.25",
            "--upstream-skill",
            str(src_25 / "upstream_skill.md"),
            "--pitfalls",
            str(src_25 / "pitfalls.md"),
            "--exemplars",
            str(src_25 / "exemplars.md"),
            "--stdlib-index",
            str(src_25 / "stdlib_index.json"),
            "--out",
            str(out_25),
        ]
    )
    assert rc == 0
    manifest_25 = json.loads(capsys.readouterr().out)
    assert manifest_25["blood_version"] == "0.0.25"

    rc2 = cli_main(
        [
            "pack-build",
            "--version",
            "0.0.26",
            "--upstream-skill",
            str(src_25 / "upstream_skill.md"),
            "--pitfalls",
            str(src_25 / "pitfalls.md"),
            "--exemplars",
            str(src_25 / "exemplars.md"),
            "--stdlib-index",
            str(src_25 / "stdlib_index.json"),
            "--lint-json",
            "--has-verify",
            "--has-rewrite",
            "--out",
            str(out_26),
        ]
    )
    assert rc2 == 0
    capsys.readouterr()

    rc3 = cli_main(["pack-upgrade", "--from-pack", str(out_25), "--to-pack", str(out_26)])
    assert rc3 == 0
    diff = json.loads(capsys.readouterr().out)
    assert diff["from_version"] == "0.0.25"
    assert diff["to_version"] == "0.0.26"
    assert "has_lint_json" in diff["added_flags"]


def test_suite_v1_42_tasks_and_live_python_parity_integrity(tmp_path: Path) -> None:
    import subprocess
    import sys

    from blood_agent_harness.pack import diff_packs, load_pack

    repo_root = Path(__file__).resolve().parents[1]
    p25 = load_pack(repo_root / "packs" / "blood-0.0.25")
    p26 = load_pack(repo_root / "packs" / "blood-0.0.26")
    delta = diff_packs(p25, p26)
    assert delta.from_version == "0.0.25"
    assert delta.to_version == "0.0.26"
    assert "std.bytes.Bytes.new" in delta.added_stdlib_symbols

    suite_tasks = load_tasks(repo_root / "benchmarks" / "suite_v1")
    assert len(suite_tasks) == 42
    blood_only = load_tasks(repo_root / "benchmarks" / "suite_v1", language="blood")
    assert len(blood_only) == 30
    by_lang: dict[str, int] = {}
    for t in suite_tasks:
        by_lang[t.language] = by_lang.get(t.language, 0) + 1
        assert set(t.reference_files) <= set(t.editable_files)
    assert by_lang == {"blood": 30, "rust": 6, "python": 6}

    # Verify all 6 Python parity tasks against REAL pytest (baseline MUST fail, reference MUST pass)
    for py_task in [t for t in suite_tasks if t.language == "python"]:
        ws = tmp_path / py_task.task_id
        ws.mkdir()
        for rel, content in py_task.baseline_files.items():
            (ws / rel).write_text(content, encoding="utf-8")
        base_rc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"], cwd=ws, capture_output=True, check=False
        ).returncode
        assert base_rc != 0, f"Baseline unexpectedly passed for {py_task.task_id}"
        for rel, content in py_task.reference_files.items():
            (ws / rel).write_text(content, encoding="utf-8")
        ref_rc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"], cwd=ws, capture_output=True, check=False
        ).returncode
        assert ref_rc == 0, f"Reference failed for {py_task.task_id}"

    # Verify all 6 Rust parity tasks when cargo is installed
    import shutil

    cargo_bin = shutil.which("cargo")
    if cargo_bin:
        for rs_task in [t for t in suite_tasks if t.language == "rust"]:
            ws = tmp_path / rs_task.task_id
            ws.mkdir()
            for rel, content in rs_task.baseline_files.items():
                p = ws / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            base_rc = subprocess.run(
                [cargo_bin, "test", "--offline", "-q"], cwd=ws, capture_output=True, check=False
            ).returncode
            assert base_rc != 0, f"Rust baseline unexpectedly passed for {rs_task.task_id}"
            for rel, content in rs_task.reference_files.items():
                p = ws / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            ref_rc = subprocess.run(
                [cargo_bin, "test", "--offline", "-q"], cwd=ws, capture_output=True, check=False
            ).returncode
            assert ref_rc == 0, f"Rust reference failed for {rs_task.task_id}"


def test_verifier_preflight_scanner_and_long_stdout_infra_bucket(tmp_path: Path, capsys) -> None:
    from blood_agent_harness.pack import load_pack

    repo_root = Path(__file__).resolve().parents[1]
    p26 = load_pack(repo_root / "packs" / "blood-0.0.26")
    ws = tmp_path / "ws"
    ws.mkdir()
    pkg = 'Package {\n  name: "demo"\n  version: "0.1.0"\n  toolchain: "0.0.26"\n  caps: []\n}\n'
    (ws / "package.blood").write_text(pkg, encoding="utf-8")
    (ws / "main.blood").write_text("namespace demo\n", encoding="utf-8")

    seen_cmds: list[list[str]] = []

    def recording_runner(cmd: list[str], cwd: Path | None, env: dict[str, str], timeout_s: float):
        seen_cmds.append(cmd)
        return 0, "", ""

    verifier = BloodVerificationRunner(
        p26,
        blood_bin="blood",
        preflight_bin="blood-preflight",
        scanner_bin="blood-scanner",
        runner=recording_runner,
    )
    report = verifier.verify_workspace(ws, baseline_package_text=pkg, allowed_caps=())
    assert report.passed
    assert [s.stage for s in report.stages] == [
        "preflight",
        "check",
        "lint",
        "vm_test",
        "blood_scanner",
    ]
    assert "--all-errors" in seen_cmds[1]
    assert "--read-only-store" not in seen_cmds[1]
    assert "--json" in seen_cmds[1]
    assert seen_cmds[2][-1] == "lint"
    assert "--json" in seen_cmds[2]
    assert "--timeout" in seen_cmds[3]

    # Infra error past char 400 on stdout must still bucket as timeout_or_transport
    def late_infra_runner(cmd: list[str], cwd: Path | None, env: dict[str, str], timeout_s: float):
        return 1, ("x" * 500) + "\ncould not start clang: ENOENT\n", "minor stderr"

    infra_verifier = BloodVerificationRunner(p26, runner=late_infra_runner)
    infra_report = infra_verifier.verify_workspace(ws, baseline_package_text=pkg, allowed_caps=())
    assert not infra_report.passed
    assert infra_report.failure_bucket == "timeout_or_transport"
    assert infra_report.stages[0].is_infra_failure is True

    # CLI `lookup` subcommand offline smoke check on BOTH 0.0.25 and 0.0.26 packs
    for pack_name in ("blood-0.0.25", "blood-0.0.26"):
        rc = cli_main(
            [
                "lookup",
                "--pack",
                str(repo_root / "packs" / pack_name),
                "--kind",
                "map",
                "--query",
                "std.*min*",
                "--blood-bin",
                "nonexistent-blood-binary-for-offline-test",
            ]
        )
        assert rc == 0
        lkp = json.loads(capsys.readouterr().out)
        assert "std.num.min" in lkp["result"]

    # CLI `check-tasks --language python` dispatches cleanly to PythonVerificationRunner
    rc_py = cli_main(
        [
            "check-tasks",
            "--pack",
            str(repo_root / "packs" / "blood-0.0.26"),
            "--tasks-dir",
            str(repo_root / "benchmarks" / "suite_v1"),
            "--language",
            "python",
        ]
    )
    assert rc_py == 0
    py_chk = json.loads(capsys.readouterr().out)
    assert py_chk["tasks_checked"] == 6
    assert py_chk["all_valid"] is True


def test_suite_v1_blood_contracts_are_explicit_and_reproducible(tmp_path: Path) -> None:
    import re
    import runpy
    import shutil

    root = Path(__file__).resolve().parents[1]
    script = Path("scripts/build_suite_v1.py")
    (tmp_path / script.parent).mkdir()
    shutil.copyfile(root / script, tmp_path / script)
    runpy.run_path(str(tmp_path / script), run_name="__main__")
    suite = root / "benchmarks" / "suite_v1"
    files = sorted(suite.glob("blood_*.json"))
    assert len(files) == 30
    for path in files:
        assert (tmp_path / path.relative_to(root)).read_bytes() == path.read_bytes()
        task = json.loads(path.read_text())
        code = [*task["reference_files"].values()]
        code.extend(task["baseline_files"][p] for p in task["protected_files"])
        reasons = set(re.findall(r'reason:\s*"([^"]+)"', "\n".join(code)))
        assert reasons, path.name
        for reason in reasons:
            assert f'"{reason}"' in task["prompt"], (path.name, reason)


def test_repair_uses_public_contract_without_disclosing_test_values(tmp_path: Path) -> None:
    from dataclasses import replace

    pack = _make_pack(tmp_path)
    suite = Path(__file__).resolve().parents[1] / "benchmarks" / "seed"
    task = next(t for t in load_tasks(suite) if t.task_id == "blood_a01_canonical_table")
    task = replace(task, prompt='Reject malformed values with reason "bad_value".')
    reply = f"```blood file=parser.blood\n{task.baseline_files['parser.blood']}\n```"
    client = _ScriptedModelClient([reply] * 3)
    failures = iter(['"oops" != "bad_value"', '"private_input" != "private_output"'])

    def run(cmd, cwd, env, timeout):
        if "test" not in cmd:
            return 0, "", ""
        return 1, "", (
            "query-v2 test scope=workspace\n"
            "hidden.example (depth 0, Direct) vm\n"
            f"  fail cases=1: assertion_failed: {next(failures, 'failed')}\n"
            "  rerun: blood test hidden.example --engine vm\n"
        )

    verifier = BloodVerificationRunner(pack, runner=run)
    result = RepairLoop(pack=pack, verifier=verifier, client=client, max_turns=3).run_task(
        task, tmp_path / "work"
    )
    assert not result.passed
    assert all(a.failed_stage == "vm_test" for a in result.attempts)
    first, second = [m[-1]["content"] for m in client.seen_messages[1:]]
    assert '"bad_value"' in first and "reason" in first
    assert "assertion" in second.lower()
    for feedback in (first, second):
        assert "query-v2" not in feedback
        assert "hidden.example" not in feedback
        assert "private_" not in feedback
    assert "private_output" in result.trajectories[1].diagnostics[0].message


def test_repair_does_not_quote_protected_compiler_context(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path)
    suite = Path(__file__).resolve().parents[1] / "benchmarks" / "seed"
    task = next(t for t in load_tasks(suite) if t.task_id == "blood_a01_canonical_table")
    reply = "```blood file=parser.blood\nnamespace wrong\n```"
    client = _ScriptedModelClient([reply] * 2)

    def run(cmd, cwd, env, timeout):
        return 1, "", "./parser_tests.blood:5:5: error: missing helper in private_assertion"

    verifier = BloodVerificationRunner(pack, runner=run)
    RepairLoop(pack=pack, verifier=verifier, client=client, max_turns=2).run_task(
        task, tmp_path / "work"
    )
    feedback = client.seen_messages[1][-1]["content"]
    assert "private_assertion" not in feedback
    assert "namespace" in feedback and "signature" in feedback
