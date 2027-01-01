"""Matrix tests use a fake gateway and never compile model output."""

import json
import runpy
from pathlib import Path
from unittest.mock import Mock

import pytest

from blood_agent_harness import load_pack, load_tasks
from blood_agent_harness.matrix import Interrupted, Matrix, Service

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def setup(tmp_path):
    tasks = load_tasks(ROOT / "benchmarks/hard_v1")[:2]
    pack = load_pack(ROOT / "packs/blood-0.0.26")
    service = Mock(spec=Service, model="m", required=["m", "other"], role="code", tokens=4096)
    service.complete.return_value = "malformed"
    service.identity = {"model": "m", "role": "code"}
    run = Matrix(tmp_path / "run", tasks, pack, service, None, "test-pin")
    return run, service


def test_unready_no_score(setup):
    run, service = setup
    service.ready.side_effect = Interrupted("roster")
    with pytest.raises(Interrupted):
        run.run(["raw_t1"])
    service.complete.assert_not_called()
    assert not list(run.root.glob("*.summary.json"))


def test_resume_preserves_completed_tasks_and_skips_finished_cell(setup):
    run, service = setup
    service.complete.side_effect = ["bad", Interrupted("503")]
    with pytest.raises(Interrupted):
        run.run(["raw_t1"])
    assert not list(run.root.glob("*.summary.json"))
    service.complete.side_effect = ["bad"]
    run.run(["raw_t1"])
    assert service.complete.call_count == 3
    assert service.ready.call_count == 2
    run.run(["raw_t1"])
    assert service.ready.call_count == 2
    assert service.complete.call_count == 3
    rows = (run.root / "raw_t1.trajectories.jsonl").read_text().splitlines()
    assert [json.loads(row)["task_id"] for row in rows] == [t.task_id for t in run.tasks]
    summary = json.loads((run.root / "raw_t1.summary.json").read_text())["summary"]
    assert summary["total_tasks"] == 2
    assert summary["bucket_counts"]["format_or_protocol"] == 2


def test_resume_after_repair_uses_saved_reply(setup):
    run, service = setup
    service.complete.side_effect = ["first", Interrupted("busy")]
    with pytest.raises(Interrupted):
        run.run(["compact_t4"])
    service.complete.side_effect = ["bad"] * 7
    run.run(["compact_t4"])
    assert service.complete.call_count == 9
    assert service.complete.call_args_list[2].args[0][2]["content"] == "first"


def test_rejects_drift_and_damage(setup):
    run, service = setup
    run.run(["raw_t1"])
    other = Matrix(run.root, run.tasks[::-1], run.pack, service, None, "test-pin")
    with pytest.raises(ValueError):
        other.run(["raw_t1"])
    receipt = next(run.root.glob("raw_t1/*/result.json"))
    receipt.write_text("{}")
    with pytest.raises(ValueError):
        run.run(["raw_t1"])
    assert service.complete.call_count == 2


@pytest.mark.parametrize("roster", [[], ["m"], ["m", "m"], ["m", "other", 1]])
def test_pair_required(roster):
    service = Service("client", "code", "m", ["other"], 4096)
    service.invoke = Mock(return_value=roster)
    with pytest.raises(Interrupted):
        service.ready()


def test_no_wrong_alias_or_transport_as_miss():
    service = Service("client", "code", "m", [], 4096)
    service.invoke = Mock(return_value={"model": "other", "choices": []})
    with pytest.raises(Interrupted):
        service.complete([])
    assert service.invoke.call_count == 1


def test_no_companion_test_values_in_repair(tmp_path):
    from blood_agent_harness.matrix import CheckpointClient

    service = Mock(model="m")
    service.complete.return_value = "first"
    client = CheckpointClient(tmp_path, service, "fake", "rust")
    messages = [{"role": "system", "content": "system"}, {"role": "user", "content": "public"}]
    client.complete(messages)
    messages.extend(
        [
            {"role": "assistant", "content": "first"},
            {"role": "user", "content": "Verification failed at stage x.\nprotected-value"},
        ]
    )
    client.complete(messages)
    assert "protected-value" not in str(service.complete.call_args)
    assert "protected-value" in messages[-1]["content"]


def test_preexisting_output_preserved(setup):
    run, service = setup
    run.root.mkdir()
    prior = run.root / "raw_t1.trajectories.jsonl"
    prior.write_text("existing work")
    with pytest.raises(ValueError):
        run.run(["raw_t1"])
    assert prior.read_text() == "existing work"
    service.ready.assert_not_called()


def test_refuse_mutable_image_and_sandbox_timeout(monkeypatch, tmp_path):
    from blood_agent_harness.sandbox import OfflineDocker, SandboxError

    with pytest.raises(ValueError):
        OfflineDocker("example:latest")
    proc = Mock(return_value=Mock(returncode=124))
    monkeypatch.setattr("subprocess.run", proc)
    with pytest.raises(SandboxError):
        OfflineDocker("sha256:" + "a" * 64)(["cargo", "test"], tmp_path, {}, 30)
    cmd = proc.call_args.args[0]
    assert {
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--user=65534:65534",
        "--env=BLOOD_TOOLCHAIN=local",
    } <= set(cmd)


@pytest.mark.parametrize("status", [429, 503])
def test_transport_errors_stop_once(monkeypatch, status):
    service = Service("client", "code", "m", [], 4096)
    proc = Mock(return_value=Mock(returncode=1, stderr=f"error HTTP {status}"))
    monkeypatch.setattr("subprocess.run", proc)
    with pytest.raises(Interrupted, match=str(status)):
        service.complete([])
    proc.assert_called_once()


def test_controller_stops_before_verifier_retry(setup):
    from blood_agent_harness.sandbox import SandboxError

    run, service = setup
    service.complete.return_value = "```blood file=solution.blood\ncode\n```"
    run.verifier = Mock()
    run.verifier.verify_workspace.return_value = Mock(failure_bucket="timeout_or_transport")
    with pytest.raises(SandboxError):
        run.run(["compact_t4"])
    assert service.complete.call_count == 1


def test_corrupt_partial_turn_stops_without_another_request(setup):
    run, service = setup
    service.complete.side_effect = ["first", Interrupted("503")]
    with pytest.raises(Interrupted):
        run.run(["compact_t4"])
    next(run.root.glob("compact_t4/*/turn-1.json")).write_text("{")
    with pytest.raises(Interrupted):
        run.run(["compact_t4"])
    assert service.complete.call_count == 2


def test_recheck_at_cell_boundary(setup):
    run, service = setup
    service.ready.side_effect = [None, Interrupted("unavailable")]
    with pytest.raises(Interrupted):
        run.run(["raw_t1", "compact_t1"])
    assert (run.root / "raw_t1.summary.json").is_file()
    assert not (run.root / "compact_t1.summary.json").exists()
    assert service.complete.call_count == 2


def test_real_cli_with_fake_transport(tmp_path, monkeypatch):
    import sys

    from blood_agent_harness import matrix

    client = tmp_path / "fake"
    client.write_text(
        "#!/usr/bin/env python3\n"
        "import json,sys\n"
        "if sys.argv[1:] == ['models']:\n"
        " print(json.dumps(['demo','second']))\n"
        "else:\n"
        " assert sys.argv[1:] == ['code','--json']\n"
        " assert json.load(sys.stdin)['max_tokens']==4096\n"
        " print(json.dumps(dict(model='demo',choices=[dict(finish_reason='stop',"
        "message=dict(role='assistant',content='no edit'))])))\n"
    )
    client.chmod(0o700)
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    original = next((ROOT / "benchmarks/hard_v1").glob("*.json"))
    (tasks / original.name).write_bytes(original.read_bytes())
    monkeypatch.setattr(matrix, "isolated_verifier", lambda *args: None)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "matrix",
            "--client",
            str(client),
            "--role",
            "code",
            "--model",
            "demo",
            "--require-model",
            "second",
            "--image",
            "fixture",
            "--pack",
            str(ROOT / "packs/blood-0.0.26"),
            "--tasks-dir",
            str(tasks),
            "--output",
            str(tmp_path / "report"),
            "--cells",
            "raw_t1",
        ],
    )
    matrix.main()
    matrix.main()
    summary = json.loads((tmp_path / "report/raw_t1.summary.json").read_text())
    assert summary["summary"]["total_tasks"] == 1
    assert summary["summary"]["pass_at_1"] == 0


def test_only_explicit_cap_can_be_scored(setup, monkeypatch):
    run, _ = setup
    client = Service("client", "code", "m", [], 4096)
    proc = Mock(
        return_value=Mock(
            returncode=1, stdout="", stderr="client: Response truncated at max_tokens\n"
        )
    )
    monkeypatch.setattr("subprocess.run", proc)
    with pytest.raises(Interrupted, match="output limit"):
        client.complete([])
    run.service = Service("client", "code", "m", [], 4096, record_limit=True)
    run.service.ready = Mock()
    run.run(["compact_t4"])
    run.run(["compact_t4"])
    assert proc.call_count == 3
    summary = json.loads((run.root / "compact_t4.summary.json").read_text())
    assert summary["output_limited"] == 2
    assert summary["summary"]["pass_at_k"] == 0
    assert summary["summary"]["bucket_counts"]["format_or_protocol"] == 2
    proc.return_value = Mock(returncode=1, stderr="private client log")
    with pytest.raises(Interrupted, match="client exit 1") as err:
        run.service.complete([])
    assert "private" not in str(err.value)


def test_empty_catalog_is_reported_without_echoing_stderr(monkeypatch):
    service = Service("client", "code", "m", [], 4096)
    proc = Mock(return_value=Mock(returncode=1, stderr="client: Pair unavailable or reloading\n"))
    monkeypatch.setattr("subprocess.run", proc)
    with pytest.raises(Interrupted, match="roster"):
        service.ready()


def test_comparison_recounts_explicit_caps_and_rejects_drift(setup):
    from blood_agent_harness.matrix import OutputLimit

    run, service = setup
    service.complete.side_effect = OutputLimit
    run.run(["compact_t4"])
    recount = runpy.run_path(str(ROOT / "scripts/compare_matrix.py"))["recount"]
    tasks = {task.task_id: task.to_dict() for task in run.tasks}
    assert recount(tasks, run.root, "compact_t4")["output_limited"] == len(tasks)
    path = run.root / "compact_t4.summary.json"
    summary = json.loads(path.read_text())
    summary["output_limited"] = 0
    path.write_text(json.dumps(summary))
    with pytest.raises(ValueError, match="summary disagrees"):
        recount(tasks, run.root, "compact_t4")
