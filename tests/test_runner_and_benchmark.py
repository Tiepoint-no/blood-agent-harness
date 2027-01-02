from __future__ import annotations

import json
from pathlib import Path

import pytest

from blood_agent_harness.benchmark import load_tasks, summarize_attempts, verify_task_integrity
from blood_agent_harness.cli import main as cli_main
from blood_agent_harness.models import CliCapabilities
from blood_agent_harness.pack import build_pack, load_pack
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
        return (
            1,
            "",
            (
                "query-v2 test scope=workspace\n"
                "hidden.example (depth 0, Direct) vm\n"
                f"  fail cases=1: assertion_failed: {next(failures, 'failed')}\n"
                "  rerun: blood test hidden.example --engine vm\n"
            ),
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


def test_openai_client_classifies_empty_output_limit_vs_malformed(monkeypatch) -> None:
    import io
    import urllib.request

    from blood_agent_harness import EmptyOutputLimitError, OpenAICompatibleClient

    class _FakeResp:
        def __init__(self, payload: dict) -> None:
            self._buf = io.BytesIO(json.dumps(payload).encode("utf-8"))

        def read(self) -> bytes:
            return self._buf.read()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    client = OpenAICompatibleClient(base_url="http://127.0.0.1:9999/v1", model_name="demo")

    for empty_content in ("", "   \n", None):
        payload = {
            "choices": [
                {
                    "finish_reason": "length",
                    "message": {"role": "assistant", "content": empty_content},
                }
            ]
        }
        monkeypatch.setattr(
            urllib.request,
            "urlopen",
            lambda req, timeout=120.0, p=payload: _FakeResp(p),
        )
        try:
            client.complete([{"role": "user", "content": "hi"}])
            raise AssertionError("expected EmptyOutputLimitError")
        except EmptyOutputLimitError as exc:
            assert "length" in str(exc)

    # stop+None, missing/null message, or non-string content must stay plain ValueError
    for bad_payload in (
        {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": None}}]},
        {"choices": [{"finish_reason": "length", "message": None}]},
        {"choices": [{"finish_reason": "length"}]},
        {
            "choices": [
                {"finish_reason": "length", "message": {"role": "assistant", "content": 123}}
            ]
        },
    ):
        monkeypatch.setattr(
            urllib.request,
            "urlopen",
            lambda req, timeout=120.0, p=bad_payload: _FakeResp(p),
        )
        try:
            client.complete([{"role": "user", "content": "hi"}])
            raise AssertionError("expected ValueError")
        except ValueError as exc:
            assert not isinstance(exc, EmptyOutputLimitError)

    # finish_reason="stop" with whitespace-only string returns raw text (handled by RepairLoop)
    stop_blank = {
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "   "}}]
    }
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=120.0: _FakeResp(stop_blank))
    assert client.complete([{"role": "user", "content": "hi"}]) == "   "

    # Non-empty truncated content still returns text so RepairLoop can inspect / retry
    partial = {
        "choices": [
            {"finish_reason": "length", "message": {"role": "assistant", "content": "partial code"}}
        ]
    }
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=120.0: _FakeResp(partial))
    assert client.complete([{"role": "user", "content": "hi"}]) == "partial code"


def test_repair_loop_recovers_from_empty_output_limit_and_blank_reply(tmp_path: Path) -> None:
    from blood_agent_harness import EmptyOutputLimitError

    pack = _make_pack(tmp_path)
    seed_dir = Path(__file__).resolve().parents[1] / "benchmarks" / "seed"
    task = [t for t in load_tasks(seed_dir) if t.task_id == "blood_a01_canonical_table"][0]
    verifier = BloodVerificationRunner(pack, runner=_fake_blood_verifier_runner)
    passing = f"```blood file=parser.blood\n{task.reference_files['parser.blood']}\n```\n"

    class _FlakyLimitClient:
        def __init__(self, actions: list[object]) -> None:
            self.model_name = "fake-reasoning-model"
            self._actions = list(actions)
            self.seen_messages: list[list[dict[str, str]]] = []

        def complete(self, messages: list[dict[str, str]]) -> str:
            self.seen_messages.append([dict(m) for m in messages])
            action = self._actions.pop(0)
            if isinstance(action, Exception):
                raise action
            return str(action)

    # Case 1: Turn 1 raises EmptyOutputLimitError, Turn 2 recovers and passes
    c1 = _FlakyLimitClient([EmptyOutputLimitError("hit 4096 max_tokens"), passing])
    out1 = RepairLoop(pack=pack, verifier=verifier, client=c1, max_turns=4).run_task(
        task, tmp_path / "work1"
    )
    assert out1.passed is True
    assert out1.turns_used == 2
    assert [a.failure_bucket for a in out1.attempts] == ["format_or_protocol", "none"]
    assert out1.attempts[0].failed_stage == "model_call"
    assert out1.trajectories[0].diagnostics[0].code == "FORMAT_EMPTY_AT_LIMIT"
    assert len({m[0]["content"] for m in c1.seen_messages}) == 1
    assert c1.seen_messages[1][2]["role"] == "assistant"
    assert c1.seen_messages[1][2]["content"].strip()
    assert "token limit" in c1.seen_messages[1][3]["content"]
    assert "```blood file=<path>" in c1.seen_messages[1][3]["content"]

    # Case 2: Turn 1 returns whitespace-only string, Turn 2 recovers without empty assistant message
    c2 = _FlakyLimitClient(["   \n  ", passing])
    out2 = RepairLoop(pack=pack, verifier=verifier, client=c2, max_turns=4).run_task(
        task, tmp_path / "work2"
    )
    assert out2.passed is True
    assert out2.turns_used == 2
    assert out2.attempts[0].failed_stage == "parse_edits"
    assert out2.trajectories[0].diagnostics[0].code == "FORMAT_EMPTY_AT_LIMIT"
    assert c2.seen_messages[1][2]["content"].strip()

    # Case 3: Repeated EmptyOutputLimitError stops cleanly at max_turns
    c3 = _FlakyLimitClient([EmptyOutputLimitError("hit cap")] * 3)
    out3 = RepairLoop(pack=pack, verifier=verifier, client=c3, max_turns=3).run_task(
        task, tmp_path / "work3"
    )
    assert out3.passed is False
    assert out3.turns_used == 3
    assert out3.final_attempt.failure_bucket == "format_or_protocol"

    # Case 4: TimeoutError and plain ValueError still abort on Turn 1
    for exc, expected_bucket, expected_code in (
        (TimeoutError("http 503"), "timeout_or_transport", "TRANSPORT_TIMEOUT"),
        (ValueError("bad json"), "format_or_protocol", "PROTOCOL_MALFORMED_RESPONSE"),
    ):
        cx = _FlakyLimitClient([exc, passing])
        outx = RepairLoop(pack=pack, verifier=verifier, client=cx, max_turns=4).run_task(
            task, tmp_path / f"work_{expected_code}"
        )
        assert outx.passed is False
        assert outx.turns_used == 1
        assert outx.final_attempt.failure_bucket == expected_bucket
        assert outx.trajectories[0].diagnostics[0].code == expected_code


def test_repair_loop_format_hint_matches_task_language(tmp_path: Path) -> None:
    from dataclasses import replace

    from blood_agent_harness import EmptyOutputLimitError

    pack = _make_pack(tmp_path)
    seed_dir = Path(__file__).resolve().parents[1] / "benchmarks" / "seed"
    task = [t for t in load_tasks(seed_dir) if t.task_id == "blood_a01_canonical_table"][0]
    rust_task = replace(task, language="rust")
    verifier = BloodVerificationRunner(pack, runner=_fake_blood_verifier_runner)
    client = _ScriptedModelClient(["no fenced blocks", "still no fenced blocks"])
    RepairLoop(pack=pack, verifier=verifier, client=client, max_turns=2).run_task(
        rust_task, tmp_path / "work_rust"
    )
    assert "```rust file=<path>" in client.seen_messages[1][-1]["content"]

    class _RustLimitClient:
        model_name = "fake-rust"

        def __init__(self) -> None:
            self.seen_messages: list[list[dict[str, str]]] = []
            self._calls = 0

        def complete(self, messages: list[dict[str, str]]) -> str:
            self.seen_messages.append([dict(m) for m in messages])
            self._calls += 1
            raise EmptyOutputLimitError("empty at cap")

    rlc = _RustLimitClient()
    RepairLoop(pack=pack, verifier=verifier, client=rlc, max_turns=2).run_task(
        rust_task, tmp_path / "work_rust_limit"
    )
    assert "```rust file=<path>" in rlc.seen_messages[1][-1]["content"]


def test_repair_loop_flags_consecutive_and_ping_pong_repeats(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path)
    seed_dir = Path(__file__).resolve().parents[1] / "benchmarks" / "seed"
    task = [t for t in load_tasks(seed_dir) if t.task_id == "blood_a01_canonical_table"][0]
    verifier = BloodVerificationRunner(pack, runner=_fake_blood_verifier_runner)

    bad_a = (
        "```blood file=parser.blood\n"
        "namespace task_a01_canonical_table\n"
        "pub fn canonical_label(name: &mut str) -> str { name }\n"
        "```\n"
    )
    bad_b = (
        "```blood file=parser.blood\n"
        "namespace task_a01_canonical_table\n"
        "pub fn canonical_label(name: str) -> str { let mut x = name; x }\n"
        "```\n"
    )
    # Turn 1: bad_a (new), Turn 2: bad_b (new), Turn 3: bad_a (ping-pong to turn 1),
    # Turn 4: bad_a (consecutive repeat of turn 1), Turn 5: bad_b (repeats turn 2)
    client = _ScriptedModelClient([bad_a, bad_b, bad_a, bad_a, bad_b, bad_a])
    outcome = RepairLoop(pack=pack, verifier=verifier, client=client, max_turns=6).run_task(
        task, tmp_path / "work_repeats"
    )
    assert outcome.passed is False
    assert outcome.turns_used == 6
    assert "Repeat detected" not in client.seen_messages[1][-1]["content"]
    assert "Repeat detected" not in client.seen_messages[2][-1]["content"]
    t4_prompt = client.seen_messages[3][-1]["content"]
    assert "Repeat detected: your submission matches rejected turn 1 verbatim." in t4_prompt
    t5_prompt = client.seen_messages[4][-1]["content"]
    assert "Repeat detected: your submission matches rejected turn 1 verbatim." in t5_prompt
    t6_prompt = client.seen_messages[5][-1]["content"]
    assert "Repeat detected: your submission matches rejected turn 2 verbatim." in t6_prompt
    for rel in task.protected_files:
        assert task.baseline_files[rel] not in t4_prompt


def test_repair_loop_repeat_fingerprint_tracks_full_multi_file_workspace(tmp_path: Path) -> None:
    from dataclasses import replace

    pack = _make_pack(tmp_path)
    seed_dir = Path(__file__).resolve().parents[1] / "benchmarks" / "seed"
    base_task = [t for t in load_tasks(seed_dir) if t.task_id == "blood_a01_canonical_table"][0]
    multi_task = replace(
        base_task,
        editable_files=("a.blood", "b.blood"),
        baseline_files={**base_task.baseline_files, "a.blood": "a0", "b.blood": "b0"},
    )

    def _always_fail_check(cmd, cwd, env, timeout_s):
        return (1, "", "a.blood:1:1: error[E1]: failed\n")

    verifier = BloodVerificationRunner(pack, runner=_always_fail_check)
    # T1: {a1, b1}; T2: {b2} -> {a1, b2}; T3: {a2, b1} -> {a2, b1};
    # T4: {b2} -> {a2, b2} (NEW state, must NOT collide with T2!);
    # T5: {a1} -> {a1, b2} (exact repeat of T2!)
    turns = [
        "```blood file=a.blood\na1\n```\n```blood file=b.blood\nb1\n```",
        "```blood file=b.blood\nb2\n```",
        "```blood file=a.blood\na2\n```\n```blood file=b.blood\nb1\n```",
        "```blood file=b.blood\nb2\n```",
        "```blood file=a.blood\na1\n```",
        "```blood file=a.blood\na3\n```",
    ]
    client = _ScriptedModelClient(turns)
    RepairLoop(pack=pack, verifier=verifier, client=client, max_turns=6).run_task(
        multi_task, tmp_path / "work_multi"
    )
    assert "Repeat detected" not in client.seen_messages[4][-1]["content"]
    assert (
        "Repeat detected: your submission matches rejected turn 2 verbatim."
        in client.seen_messages[5][-1]["content"]
    )


def test_repair_loop_skips_repeat_tracking_on_non_timeout_infra_failure(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path)
    seed_dir = Path(__file__).resolve().parents[1] / "benchmarks" / "seed"
    task = [t for t in load_tasks(seed_dir) if t.task_id == "blood_a01_canonical_table"][0]
    calls = {"n": 0}

    def _flaky_infra(cmd, cwd, env, timeout_s):
        calls["n"] += 1
        if calls["n"] == 1:
            return (127, "", "blood_not_found")
        return (1, "", "parser.blood:1:1: error[E1]: failed\n")

    verifier = BloodVerificationRunner(pack, runner=_flaky_infra)
    same = "```blood file=parser.blood\nnamespace task_a01_canonical_table\n```\n"
    client = _ScriptedModelClient([same, same, same])
    RepairLoop(pack=pack, verifier=verifier, client=client, max_turns=3).run_task(
        task, tmp_path / "work_infra"
    )
    # Turn 2 retries the exact code after a Turn 1 infra failure -> must NOT flag repeat
    assert "Repeat detected" not in client.seen_messages[2][-1]["content"]

    # Contrast: timeout (exit 124) IS tracked as a rejected submission so loops still break
    def _always_timeout(cmd, cwd, env, timeout_s):
        return (124, "", "command timed out")

    to_verifier = BloodVerificationRunner(pack, runner=_always_timeout)
    to_client = _ScriptedModelClient([same, same, same])
    RepairLoop(pack=pack, verifier=to_verifier, client=to_client, max_turns=3).run_task(
        task, tmp_path / "work_timeout"
    )
    assert (
        "Repeat detected: your submission matches rejected turn 1 verbatim."
        in to_client.seen_messages[2][-1]["content"]
    )


def test_openai_client_captures_usage_validates_params_and_resets_on_error(monkeypatch) -> None:
    import urllib.error

    from blood_agent_harness.runner import EmptyOutputLimitError, OpenAICompatibleClient

    for bad_max in (0, -1, True, 4096.0):
        with pytest.raises(ValueError, match="max_tokens"):
            OpenAICompatibleClient(
                base_url="http://127.0.0.1:9999/v1", model_name="m", max_tokens=bad_max
            )
    for bad_temp in (-0.1, 2.5, float("nan"), float("inf"), float("-inf"), True, False, "0.1"):
        with pytest.raises(ValueError, match="temperature"):
            OpenAICompatibleClient(
                base_url="http://127.0.0.1:9999/v1", model_name="m", temperature=bad_temp
            )

    responses: list[bytes | Exception] = [
        json.dumps(
            {
                "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1200, "completion_tokens": 345},
            }
        ).encode(),
        json.dumps(
            {
                "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
                "usage": {"prompt_tokens": 1500, "completion_tokens": 4096},
            }
        ).encode(),
        json.dumps(
            {
                "choices": [{"message": {"content": "bad usage"}, "finish_reason": ""}],
                "usage": {"prompt_tokens": True, "completion_tokens": -5},
            }
        ).encode(),
        json.dumps(
            {
                "choices": [{"message": {"content": None}, "finish_reason": "content_filter"}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 12},
            }
        ).encode(),
        b"not-json",
        urllib.error.URLError("offline"),
    ]

    class _Resp:
        def __init__(self, data: bytes) -> None:
            self._data = data

        def read(self) -> bytes:
            return self._data

        def __enter__(self) -> _Resp:
            return self

        def __exit__(self, *args) -> None:
            return None

    def _fake_urlopen(req, timeout=0):
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return _Resp(item)

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)
    client = OpenAICompatibleClient(
        base_url="http://127.0.0.1:9999/v1",
        model_name="demo",
        max_tokens=6144,
        temperature=0.0,
    )
    assert client.complete([{"role": "user", "content": "hi"}]) == "ok"
    assert client.last_usage == {
        "prompt_tokens": 1200,
        "completion_tokens": 345,
        "finish_reason": "stop",
    }

    with pytest.raises(EmptyOutputLimitError):
        client.complete([{"role": "user", "content": "hi"}])
    assert client.last_usage == {
        "prompt_tokens": 1500,
        "completion_tokens": 4096,
        "finish_reason": "length",
    }

    assert client.complete([{"role": "user", "content": "hi"}]) == "bad usage"
    assert client.last_usage == {
        "prompt_tokens": None,
        "completion_tokens": None,
        "finish_reason": None,
    }

    with pytest.raises(ValueError, match="must be a string"):
        client.complete([{"role": "user", "content": "hi"}])
    assert client.last_usage == {
        "prompt_tokens": 0,
        "completion_tokens": 12,
        "finish_reason": "content_filter",
    }

    with pytest.raises(ValueError, match="non-JSON"):
        client.complete([{"role": "user", "content": "hi"}])
    assert client.last_usage is None

    with pytest.raises(TimeoutError):
        client.complete([{"role": "user", "content": "hi"}])
    assert client.last_usage is None


def test_repair_loop_and_cli_run_eval_propagate_usage_and_flags(
    monkeypatch, tmp_path: Path
) -> None:
    from blood_agent_harness.models import TrajectoryRecord
    from blood_agent_harness.runner import EmptyOutputLimitError

    # TrajectoryRecord omits None usage keys and preserves explicit 0 counts
    none_dict = TrajectoryRecord(
        task_id="t",
        blood_version="0.0.26",
        pack_sha256="sha",
        model="m",
        turn=1,
        candidate_files={},
        failure_bucket="none",
        diagnostics=(),
        passed=True,
        latency_ms=1.0,
    ).to_dict()
    assert "prompt_tokens" not in none_dict
    assert "completion_tokens" not in none_dict
    assert "finish_reason" not in none_dict
    zero_dict = TrajectoryRecord(
        task_id="t",
        blood_version="0.0.26",
        pack_sha256="sha",
        model="m",
        turn=1,
        candidate_files={},
        failure_bucket="none",
        diagnostics=(),
        passed=True,
        latency_ms=1.0,
        prompt_tokens=0,
        completion_tokens=0,
        finish_reason="stop",
    ).to_dict()
    assert zero_dict["prompt_tokens"] == 0 and zero_dict["completion_tokens"] == 0

    root = Path(__file__).resolve().parents[1]
    pack = load_pack(root / "packs" / "blood-0.0.26")
    task = load_tasks(root / "benchmarks" / "hard_v1", language="blood")[0]
    edit_file = task.editable_files[0]
    good_reply = f"```blood file={edit_file}\n{task.reference_files[edit_file]}\n```"

    class _UsageClient:
        model_name = "demo-usage"

        def __init__(self) -> None:
            self.last_usage: dict | None = None
            self.turn = 0

        def complete(self, messages: list[dict[str, str]]) -> str:
            self.turn += 1
            if self.turn == 1:
                self.last_usage = {
                    "prompt_tokens": 900,
                    "completion_tokens": 4096,
                    "finish_reason": "length",
                }
                raise EmptyOutputLimitError("empty at cap")
            self.last_usage = {
                "prompt_tokens": 1100,
                "completion_tokens": 220,
                "finish_reason": "stop",
            }
            return good_reply

    def _ok_runner(cmd, cwd, env, timeout_s):
        return (0, "", "")

    client = _UsageClient()
    outcome = RepairLoop(
        pack=pack,
        verifier=BloodVerificationRunner(pack, runner=_ok_runner),
        client=client,
        max_turns=3,
    ).run_task(task, tmp_path / "work")
    assert outcome.passed
    d1, d2 = (tr.to_dict() for tr in outcome.trajectories)
    assert d1["prompt_tokens"] == 900 and d1["completion_tokens"] == 4096
    assert d1["finish_reason"] == "length"
    assert d2["prompt_tokens"] == 1100 and d2["completion_tokens"] == 220
    assert d2["finish_reason"] == "stop"

    # CLI run-eval passes --max-tokens and --temperature and sums token totals
    captured: dict = {}

    class _CliFakeClient:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)
            self.model_name = kwargs["model_name"]
            self.last_usage = {
                "prompt_tokens": 500,
                "completion_tokens": 125,
                "finish_reason": "stop",
            }

        def complete(self, messages: list[dict[str, str]]) -> str:
            return good_reply

    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    (tasks_dir / f"{task.task_id}.json").write_text(json.dumps(task.to_dict()), encoding="utf-8")
    out_sum = tmp_path / "summary.json"
    out_traj = tmp_path / "traj.jsonl"

    monkeypatch.setattr("blood_agent_harness.cli.OpenAICompatibleClient", _CliFakeClient)
    monkeypatch.setattr(
        "blood_agent_harness.cli.BloodVerificationRunner",
        lambda p, **kw: BloodVerificationRunner(
            p, runner=lambda cmd, cwd, env, timeout_s: (0, "", ""), **kw
        ),
    )
    rc = cli_main(
        [
            "run-eval",
            "--pack",
            str(root / "packs" / "blood-0.0.26"),
            "--tasks-dir",
            str(tasks_dir),
            "--base-url",
            "http://127.0.0.1:9999/v1",
            "--model",
            "demo",
            "--max-tokens",
            "6144",
            "--temperature",
            "0.25",
            "--out",
            str(out_sum),
            "--trajectories-out",
            str(out_traj),
        ]
    )
    assert rc == 0
    assert captured["max_tokens"] == 6144
    assert captured["temperature"] == 0.25
    summary_doc = json.loads(out_sum.read_text(encoding="utf-8"))
    assert summary_doc["summary"]["pass_at_1"] == 1
    assert summary_doc["max_tokens"] == 6144
    assert summary_doc["temperature"] == 0.25
    assert summary_doc["total_prompt_tokens"] == 500
    assert summary_doc["total_completion_tokens"] == 125
    traj_row = json.loads(out_traj.read_text(encoding="utf-8").splitlines()[0])
    assert traj_row["prompt_tokens"] == 500 and traj_row["completion_tokens"] == 125
    assert traj_row["finish_reason"] == "stop"


def test_transient_http_503_recovery_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import urllib.error

    from blood_agent_harness import TransientTransportError
    from blood_agent_harness.cli import main as cli_main
    from blood_agent_harness.diagnostics import parse_diagnostics
    from blood_agent_harness.runner import OpenAICompatibleClient

    # 1. OpenAICompatibleClient maps HTTP 503 to TransientTransportError (a TimeoutError
    #    subclass) and other HTTP errors (e.g. 502) to plain TimeoutError.
    def _raise_http(code: int):
        def _urlopen(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, code, f"HTTP {code}", hdrs=None, fp=None)

        return _urlopen

    http_client = OpenAICompatibleClient(
        base_url="http://127.0.0.1:9999/v1", model_name="demo", max_tokens=4096
    )
    monkeypatch.setattr("urllib.request.urlopen", _raise_http(503))
    with pytest.raises(TransientTransportError):
        http_client.complete([{"role": "user", "content": "hi"}])

    monkeypatch.setattr("urllib.request.urlopen", _raise_http(502))
    with pytest.raises(TimeoutError) as exc_502:
        http_client.complete([{"role": "user", "content": "hi"}])
    assert not isinstance(exc_502.value, TransientTransportError)

    # 2. RepairLoop rejects invalid max_transient_retries (negative or bool).
    root = Path(__file__).resolve().parents[1]
    pack = load_pack(root / "packs" / "blood-0.0.30")
    task = [
        t for t in load_tasks(root / "benchmarks" / "seed")
        if t.task_id == "blood_a01_canonical_table"
    ][0]
    verifier = BloodVerificationRunner(pack, runner=lambda cmd, cwd, env, timeout_s: (0, "", ""))
    good_reply = (
        "```blood file=parser.blood\n"
        "namespace task_a01_canonical_table\n"
        "pub fn canonical_label(name: str) -> str { name }\n"
        "```\n"
    )

    class _ScriptedTransientClient:
        model_name = "demo-503"

        def __init__(self, steps: list[object]) -> None:
            self._steps = list(steps)
            self.seen_messages: list[list[dict[str, str]]] = []
            self.last_usage: dict[str, object] | None = None

        def complete(self, messages: list[dict[str, str]]) -> str:
            self.seen_messages.append([dict(m) for m in messages])
            step = self._steps.pop(0)
            if isinstance(step, Exception):
                self.last_usage = None
                raise step
            self.last_usage = {
                "prompt_tokens": 400,
                "completion_tokens": 80,
                "finish_reason": "stop",
            }
            assert isinstance(step, str)
            return step

    for bad in (-1, True, False):
        with pytest.raises(ValueError, match="max_transient_retries"):
            RepairLoop(
                pack=pack,
                verifier=verifier,
                client=_ScriptedTransientClient([good_reply]),
                max_transient_retries=bad,  # type: ignore[arg-type]
            )

    # 3. Default max_transient_retries=0 aborts on Turn 1 (backwards compatible).
    c_default = _ScriptedTransientClient([TransientTransportError("http 503"), good_reply])
    out_default = RepairLoop(pack=pack, verifier=verifier, client=c_default, max_turns=4).run_task(
        task, tmp_path / "work_default"
    )
    assert out_default.passed is False
    assert out_default.turns_used == 1
    assert out_default.trajectories[0].diagnostics[0].code == "TRANSPORT_HTTP_503"

    # 4. max_transient_retries=1 logs Turn 1 honestly and recovers on Turn 2.
    c_recover = _ScriptedTransientClient([TransientTransportError("http 503"), good_reply])
    out_recover = RepairLoop(
        pack=pack, verifier=verifier, client=c_recover, max_turns=4, max_transient_retries=1
    ).run_task(task, tmp_path / "work_recover")
    assert out_recover.passed is True
    assert out_recover.turns_used == 2
    assert out_recover.attempts[0].failure_bucket == "timeout_or_transport"
    assert out_recover.trajectories[0].diagnostics[0].code == "TRANSPORT_HTTP_503"
    assert "HTTP 503" in c_recover.seen_messages[1][-1]["content"]

    # 5. Repeated 503s stop cleanly once retry budget is exhausted (2 turns total for retries=1).
    c_exhaust = _ScriptedTransientClient(
        [TransientTransportError("503 #1"), TransientTransportError("503 #2"), good_reply]
    )
    out_exhaust = RepairLoop(
        pack=pack, verifier=verifier, client=c_exhaust, max_turns=4, max_transient_retries=1
    ).run_task(task, tmp_path / "work_exhaust")
    assert out_exhaust.passed is False
    assert out_exhaust.turns_used == 2
    assert out_exhaust.final_attempt.failure_bucket == "timeout_or_transport"

    # 6. Plain TimeoutError (e.g. 502/socket timeout) still aborts on Turn 1 even with retries=1.
    c_plain = _ScriptedTransientClient([TimeoutError("socket timeout"), good_reply])
    out_plain = RepairLoop(
        pack=pack, verifier=verifier, client=c_plain, max_turns=4, max_transient_retries=1
    ).run_task(task, tmp_path / "work_plain")
    assert out_plain.passed is False
    assert out_plain.turns_used == 1
    assert out_plain.trajectories[0].diagnostics[0].code == "TRANSPORT_TIMEOUT"

    # 6b. max_turns=1 never retries past max_turns even when max_transient_retries=1.
    c_one = _ScriptedTransientClient([TransientTransportError("http 503"), good_reply])
    out_one = RepairLoop(
        pack=pack, verifier=verifier, client=c_one, max_turns=1, max_transient_retries=1
    ).run_task(task, tmp_path / "work_one_turn")
    assert out_one.passed is False
    assert out_one.turns_used == 1
    assert len(c_one.seen_messages) == 1

    # 7. CLI --max-transient-retries wires through and records in summary JSON.
    tasks_dir = tmp_path / "tasks_503"
    tasks_dir.mkdir()
    (tasks_dir / f"{task.task_id}.json").write_text(json.dumps(task.to_dict()), encoding="utf-8")
    out_sum = tmp_path / "summary_503.json"
    cli_client = _ScriptedTransientClient([TransientTransportError("http 503"), good_reply])
    monkeypatch.setattr("blood_agent_harness.cli.OpenAICompatibleClient", lambda **kw: cli_client)
    monkeypatch.setattr(
        "blood_agent_harness.cli.BloodVerificationRunner",
        lambda p, **kw: BloodVerificationRunner(
            p, runner=lambda cmd, cwd, env, timeout_s: (0, "", ""), **kw
        ),
    )
    rc = cli_main(
        [
            "run-eval",
            "--pack",
            str(root / "packs" / "blood-0.0.30"),
            "--tasks-dir",
            str(tasks_dir),
            "--base-url",
            "http://127.0.0.1:9999/v1",
            "--model",
            "demo",
            "--max-transient-retries",
            "1",
            "--out",
            str(out_sum),
        ]
    )
    assert rc == 0
    doc = json.loads(out_sum.read_text(encoding="utf-8"))
    assert doc["max_transient_retries"] == 1
    assert doc["summary"]["pass_at_k"] == 1
    assert doc["summary"]["pass_at_1"] == 0

    # 8. 0.0.29 / 0.0.30 diagnostic hints fire cleanly without false-positiving on `implicitly`.
    d_view = parse_diagnostics(
        "", "src.blood:4:1: error: view_escapes from lent local", workspace=tmp_path
    )
    assert any("0.0.30+" in d.hint for d in d_view)
    d_impl = parse_diagnostics(
        "", "src.blood:8:1: error: syntax_error: pub impl not allowed", workspace=tmp_path
    )
    assert any("0.0.29+" in d.hint for d in d_impl)
    d_fp = parse_diagnostics(
        "",
        "src.blood:9:1: error: privacy_violation: field secret implicitly captured",
        workspace=tmp_path,
    )
    assert not any("0.0.29+" in d.hint for d in d_fp)
