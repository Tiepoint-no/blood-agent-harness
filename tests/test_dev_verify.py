"""Developer verification runs offline, without an endpoint or installed Blood."""

import json
from pathlib import Path

import pytest

from blood_agent_harness.cli import main

PACK = Path(__file__).resolve().parents[1] / "packs/blood-0.0.30"
PACKAGE = 'Package { name: "demo" version: "1.0.0" toolchain: "0.0.30" caps: [] }'


@pytest.fixture
def project(tmp_path):
    workspace = tmp_path / "demo"
    workspace.mkdir()
    (workspace / "package.blood").write_text(PACKAGE)
    (tmp_path / "base").write_text(PACKAGE)
    compiler = tmp_path / "blood"
    compiler.write_text(
        '#!/bin/sh\necho "$@" >> "$0.log"\n'
        'if [ "$1" = --version ]; then echo "blood 0.0.30 (#abc)"; fi\n'
    )
    compiler.chmod(0o755)
    return [
        "verify",
        "--workspace",
        str(workspace),
        "--pack",
        str(PACK),
        "--baseline-package",
        str(tmp_path / "base"),
        "--strict-toolchain",
        "--blood-bin",
        str(compiler),
    ]


def test_verified_identity(project, capsys):
    assert main(project) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["passed"]
    assert "vm_tests" not in data["stages"][2]
    assert data["toolchain"]["compiler"] == "0.0.30"
    assert len(data["toolchain"]["pack_sha256"]) == 64
    assert [s["stage"] for s in data["stages"]] == ["check", "lint", "vm_test"]


@pytest.mark.parametrize("change", ["compiler", "candidate", "base", "missing", "caps", "same"])
def test_stop_before_checks(project, tmp_path, change, capsys):
    candidate = tmp_path / "demo/package.blood"
    base = tmp_path / "base"
    if change == "compiler":
        compiler = tmp_path / "blood"
        compiler.write_text(compiler.read_text().replace("0.0.30", "0.0.28"))
    elif change == "candidate":
        candidate.write_text(PACKAGE.replace("0.0.30", "0.0.28"))
    elif change == "base":
        base.write_text(PACKAGE.replace("0.0.30", "0.0.28"))
    elif change == "missing":
        base.unlink()
    elif change == "same":
        project[6] = str(candidate)
    else:
        candidate.write_text(PACKAGE.replace("[]", "[.Fs]"))
    assert main(project) != 0
    data = json.loads(capsys.readouterr().out)
    assert not data["passed"] and not data["stages"]
    if change == "caps":
        assert data["failed_stage"] == "capability_guard"
    log = tmp_path / "blood.log"
    assert not log.exists() or log.read_text().splitlines() == ["--version"]


def test_git_change_workflow(project, tmp_path, monkeypatch):
    import os
    import subprocess

    monkeypatch.delenv("BLOOD_TOOLCHAINS", raising=False)
    monkeypatch.delenv("BLOOD_MIN_VM_TESTS", raising=False)

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)

    git("init", "-q")
    git("add", "demo/package.blood")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "base",
    )

    def verify(base):
        return subprocess.run(
            ["sh", "scripts/verify-change.sh", str(tmp_path / "demo"), base, str(PACK)],
            cwd=PACK.parents[1],
            env={**os.environ, "BLOOD_BIN": project[-1]},
            capture_output=True,
            text=True,
        )

    # The compiler can write disposable files but must not dirty the source tree.
    compiler = Path(project[-1])
    compiler.write_text(compiler.read_text().replace("#!/bin/sh", "#!/bin/sh\ntouch stage.tmp"))
    result = verify("HEAD")
    assert result.returncode == 0
    expected = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True)
    assert json.loads(result.stdout)["base_commit"] == expected.strip()
    assert not (tmp_path / "demo/stage.tmp").exists()
    # Keep a reachable local promisor so accidental lazy fetching would succeed.
    git("config", "uploadpack.allowFilter", "true")
    clone = tmp_path / "partial"
    git("clone", "--no-checkout", "--filter=blob:none", tmp_path.as_uri(), str(clone))
    (clone / "demo").mkdir()
    (clone / "demo/package.blood").write_text(PACKAGE)
    missing = subprocess.run(
        ["sh", "scripts/verify-change.sh", str(clone / "demo"), "HEAD", str(PACK)],
        cwd=PACK.parents[1],
        env={**os.environ, "BLOOD_BIN": project[-1]},
        capture_output=True,
    )
    assert missing.returncode == 2
    invalid = verify("missing-ref")
    assert invalid.returncode == 2
    assert json.loads(invalid.stdout)["failed_stage"] == "setup"
    assert not (tmp_path / "demo/stage.tmp").exists()
    tools = tmp_path / "versions" / "v0.0.30"
    tools.mkdir(parents=True)
    (tools / "blood").symlink_to(project[-1])
    env = {**os.environ, "BLOOD_TOOLCHAINS": str(tools.parent)}
    env.pop("BLOOD_BIN", None)
    cmd = ["sh", "scripts/verify-change.sh", str(tmp_path / "demo"), "HEAD"]
    result = subprocess.run(cmd, cwd=PACK.parents[1], env=env, capture_output=True)
    assert result.returncode == 0
    assert json.loads(result.stdout)["toolchain"]["baseline"] == "0.0.30"
    guarded = subprocess.run(
        cmd, cwd=PACK.parents[1], env={**env, "BLOOD_MIN_VM_TESTS": "1"}, capture_output=True
    )
    assert guarded.returncode == 1
    assert json.loads(guarded.stdout)["failed_stage"] == "vm_test"
    native_env = {**env, "BLOOD_MIN_NATIVE_TESTS": "1"}
    refused = subprocess.run(cmd, cwd=PACK.parents[1], env=native_env, capture_output=True)
    assert refused.returncode == 2
    native = subprocess.run(
        [*cmd[:2], "--native", *cmd[2:]], cwd=PACK.parents[1], env=native_env, capture_output=True
    )
    assert native.returncode == 1
    assert json.loads(native.stdout)["failed_stage"] == "native_test"
    env["BLOOD_BIN"] = project[-1]
    assert subprocess.run(cmd, cwd=PACK.parents[1], env=env).returncode == 2
    (tmp_path / "demo/package.blood").write_text(PACKAGE.replace("[]", "[.Fs]"))
    result = verify("HEAD")
    assert result.returncode == 1
    assert json.loads(result.stdout)["failed_stage"] == "capability_guard"


@pytest.fixture
def auto(project, tmp_path):
    tools = tmp_path / "compiler versions" / "v0.0.30"
    tools.mkdir(parents=True)
    (tmp_path / "blood").rename(tools / "blood")
    return [
        "verify",
        "--workspace",
        str(tmp_path / "demo"),
        "--baseline-package",
        str(tmp_path / "base"),
        "--packs-dir",
        str(PACK.parent),
        "--toolchains-dir",
        str(tools.parent),
    ]


def test_select_from_base(auto, capsys):
    assert main([*auto, "--native"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["toolchain"]["compiler"] == data["toolchain"]["pack"] == "0.0.30"
    assert data["stages"][-1]["stage"] == "native_test"


@pytest.mark.parametrize("reason", ["changed", "bad-pin", "absent-pack", "absent-bin", "wrong-bin"])
def test_selection_stops_without_fallback(auto, tmp_path, capsys, reason):
    candidate = tmp_path / "demo/package.blood"
    compiler = Path(auto[-1]) / "v0.0.30/blood"
    if reason == "changed":
        candidate.write_text(PACKAGE.replace("0.0.30", "0.0.28"))
    elif reason == "bad-pin":
        for path in (tmp_path / "base", candidate):
            path.write_text(PACKAGE.replace("0.0.30", "../0.0.30"))
    elif reason == "absent-pack":
        auto[6] = str(tmp_path / "absent")
    elif reason == "absent-bin":
        compiler.unlink()
    else:
        compiler.write_text(compiler.read_text().replace("0.0.30", "0.0.28"))
    assert main(auto) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["failed_stage"] == "setup" and not data["stages"]
    log = compiler.with_suffix(".log")
    if reason == "wrong-bin":
        assert log.read_text().splitlines() == ["--version"]
    else:
        assert not log.exists()


def test_no_implicit_working_baseline(auto, capsys):
    del auto[3:5]
    assert main(auto) == 2
    assert "--baseline-package" in json.loads(capsys.readouterr().out)["error"]


def test_helper_runs_from_project_root_with_relative_workspace(project, tmp_path):
    import os
    import subprocess

    workspace = tmp_path / "demo"
    script = PACK.parents[1] / "scripts/verify-change.sh"
    env = dict(os.environ, BLOOD_BIN=project[-1])
    env.pop("BLOOD_TOOLCHAINS", None)
    env.pop("BLOOD_MIN_VM_TESTS", None)
    subprocess.run(["git", "init", "-q"], cwd=workspace, check=True)
    subprocess.run(["git", "add", "package.blood"], cwd=workspace, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "base",
        ],
        cwd=workspace,
        check=True,
    )
    result = subprocess.run(
        [str(script), ".", "HEAD"], cwd=workspace, env=env, text=True, capture_output=True
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["passed"]


def vm_summary(count):
    return (
        f"ok listed=0 picked={count} executed={count} passed={count} "
        "failed=0 skipped=0 refused=0"
    )


@pytest.mark.parametrize(
    ("output", "count", "expected"),
    [
        (vm_summary(8), 8, 0),
        (vm_summary(9), 9, 0),
        (vm_summary(7), 7, 1),
        (vm_summary(0), 0, 1),
        ("", None, 1),
        (vm_summary(8) + "\n" + vm_summary(7), None, 1),
        (vm_summary(8).replace("executed=8", "executed=7"), None, 1),
        (vm_summary(8).replace("failed=0", "failed=1"), None, 1),
        (vm_summary(8).replace("skipped=0", "skipped=1"), None, 1),
        (vm_summary(8).replace("refused=0", "refused=1"), None, 1),
    ],
)
def test_vm_minimum(project, capsys, output, count, expected):
    compiler = Path(project[-1])
    with compiler.open("a") as script:
        script.write(
            'case "$*" in *"--engine vm"*)\n'
            'echo "warning" >&2\n'
            f"echo '{'x' * 480}'\n"
            f"echo '{output}'\n"
            ";; esac\n"
        )
    assert main([*project, "--min-vm-tests", "8", "--native"]) == expected
    report = json.loads(capsys.readouterr().out)
    vm = report["stages"][2]
    assert vm["vm_tests"] == {"minimum": 8, "passed": count}
    assert vm["exit_code"] == 0
    assert vm["passed"] == report["passed"] == (expected == 0)
    if expected:
        assert report["failed_stage"] == "vm_test"
        assert len(report["stages"]) == 3
        assert report["diagnostics"][0]["code"] == "HARNESS_VM_TEST_COUNT"


def test_invalid_minimum(project, capsys):
    assert main([*project, "--min-vm-tests", "0"]) == 2
    assert json.loads(capsys.readouterr().out)["failed_stage"] == "setup"

def test_minimum_does_not_mask_a_compiler_failure(project, capsys):
    compiler = Path(project[-1])
    with compiler.open("a") as script:
        script.write('case "$*" in *"--engine vm"*) exit 7 ;; esac\n')
    assert main([*project, "--min-vm-tests", "8"]) == 1
    stage = json.loads(capsys.readouterr().out)["stages"][-1]
    assert stage["exit_code"] == 7
    assert "vm_tests" not in stage


@pytest.mark.parametrize("output, count, status", [
    (vm_summary(9), 9, 0),
    (vm_summary(10), 10, 0),
    (vm_summary(8), 8, 1),
    ("", None, 1),
    (vm_summary(9) + "\n" + vm_summary(9), None, 1),
])
def test_native_minimum_is_independent(project, capsys, output, count, status):
    with Path(project[-1]).open("a") as script:
        script.write(
            'case "$*" in\n'
            f"""*"--engine vm"*) echo '{vm_summary(8)}' ;;\n"""
            f"""*"--engine native"*) echo '{output}' >&2 ;; esac\n"""
        )
    assert main([*project, "--native", "--min-vm-tests", "8", "--min-native-tests", "9"]) == status
    report = json.loads(capsys.readouterr().out)
    vm, native = report["stages"][-2:]
    assert vm["vm_tests"] == {"minimum": 8, "passed": 8}
    assert native["native_tests"] == {"minimum": 9, "passed": count}
    assert "vm_tests" not in native and "native_tests" not in vm
    assert native["exit_code"] == 0
    if status:
        assert report["failed_stage"] == "native_test"
        assert report["diagnostics"][0]["code"] == "HARNESS_NATIVE_TEST_COUNT"


@pytest.mark.parametrize(
    "args", [["--min-native-tests", "9"], ["--native", "--min-native-tests", "0"]]
)
def test_native_minimum_requires_explicit_native_and_positive_count(project, capsys, args):
    assert main([*project, *args]) == 2
    assert json.loads(capsys.readouterr().out)["failed_stage"] == "setup"
    log = Path(project[-1] + ".log")
    assert not log.exists() or "--engine" not in log.read_text()


def test_staged_requires_git_base(project, capsys):
    assert main([*project, "--staged"]) == 2
    assert "--git-base" in json.loads(capsys.readouterr().out)["error"]


def test_staged_package_only(project, tmp_path, monkeypatch):
    import os
    import subprocess

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    package = tmp_path / "demo"
    manifest = package / "package.blood"
    git("init", "-q")
    git("add", "demo")
    git(
        "-c", "user.name=Test", "-c", "user.email=t@example.org",
        "commit", "--no-gpg-sign", "-qm", "base",
    )
    (tmp_path / "outside").write_text("outside")
    (package / "sub dir").mkdir()
    source = package / "sub dir/input"
    git("config", "core.autocrlf", "false")
    source.write_bytes(b"staged\r\n\x00")
    git("add", "demo", "outside")
    tree = git("write-tree", "--prefix=demo/")
    source.write_text("unstaged")
    (package / "extra").write_text("untracked")
    with Path(project[-1]).open("a") as script:
        script.write(
            'if [ "$1" != --version ]; then\n'
            '  test ! -e outside && test ! -e extra || exit 8\n'
            """  printf 'staged\\r\\n\\000' | cmp - 'sub dir/input' || exit 9\n"""
            'fi\n'
        )
    for key in ("BLOOD_TOOLCHAINS", "BLOOD_MIN_VM_TESTS", "BLOOD_MIN_NATIVE_TESTS"):
        monkeypatch.delenv(key, raising=False)

    def verify():
        result = subprocess.run(
            [str(PACK.parents[1] / "scripts/verify-change.sh"), "--staged", "--native",
             str(package), "HEAD", str(PACK)],
            env={**os.environ, "BLOOD_BIN": project[-1]}, capture_output=True, text=True,
        )
        return result.returncode, json.loads(result.stdout)

    status, report = verify()
    assert status == 0
    assert report["staged_tree"] == tree
    summary = subprocess.run(
        [str(PACK.parents[1] / "scripts/verify-change.sh"), "--staged", "--native",
         "--summary", str(package), "HEAD", str(PACK)],
        env={**os.environ, "BLOOD_BIN": project[-1]}, capture_output=True, text=True, check=True,
    )
    assert summary.stdout.strip() == f"Blood staged {tree[:12]} passed"
    assert report["stages"][-1]["stage"] == "native_test"
    assert source.read_text() == "unstaged"
    assert git("write-tree", "--prefix=demo/") == tree
    manifest.write_text(PACKAGE.replace("[]", "[.Fs]"))
    git("add", "demo/package.blood")
    manifest.write_text(PACKAGE)
    status, report = verify()
    assert status == 1 and report["failed_stage"] == "capability_guard"
    (package / "link").symlink_to("package.blood")
    git("add", "demo/link")
    status, report = verify()
    assert status == 2 and "regular" in report["error"]
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "other-index"))
    status, report = verify()
    assert status == 2 and "default Git index" in report["error"]


def test_staged_verification_in_git_commit(project, tmp_path, monkeypatch):
    import shlex
    import subprocess

    def git(*args, check=True):
        return subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
             "-c", "commit.gpgsign=false", "-c", "core.hooksPath=hooks", *args],
            cwd=tmp_path, check=check, capture_output=True, text=True,
        )

    git("init", "-q")
    git("add", "demo/package.blood")
    git("commit", "-qm", "base")
    hook = tmp_path / "hooks/pre-commit"
    hook.parent.mkdir()
    command = shlex.join([
        str(PACK.parents[1] / "scripts/verify-change.sh"), "--staged", "demo", "HEAD", str(PACK),
    ])
    hook.write_text(f"#!/bin/sh\nexec {command} >report.json\n")
    hook.chmod(0o755)
    monkeypatch.setenv("BLOOD_BIN", project[-1])
    for key in ("BLOOD_TOOLCHAINS", "BLOOD_MIN_VM_TESTS", "BLOOD_MIN_NATIVE_TESTS"):
        monkeypatch.delenv(key, raising=False)

    manifest = tmp_path / "demo/package.blood"
    manifest.write_text(PACKAGE.replace("[]", "[.Fs]"))
    git("add", "demo/package.blood")
    manifest.write_text(PACKAGE)
    result = git("commit", "-qm", "broken", check=False)
    assert result.returncode != 0
    report = tmp_path / "report.json"
    assert json.loads(report.read_text())["failed_stage"] == "capability_guard"
    git("add", "demo/package.blood")
    (tmp_path / "demo/edit.blood").write_text("namespace demo\n")
    git("add", "demo/edit.blood")
    git("commit", "-qm", "valid")
    assert json.loads(report.read_text())["staged_tree"] == git(
        "rev-parse", "HEAD:demo"
    ).stdout.strip()

    # A path-limited commit uses a temporary index. Never check the regular
    # index and claim that the temporary one passed.
    (tmp_path / "demo/edit.blood").write_text("namespace changed\n")
    result = git("commit", "-qm", "partial", "--only", "demo/edit.blood", check=False)
    assert result.returncode != 0
    assert "default Git index" in json.loads(report.read_text())["error"]


def test_summary_preserves_status_and_counts(project, capsys):
    with Path(project[-1]).open("a") as script:
        script.write(
            'case "$*" in\n'
            f"""*"--engine vm"*) echo '{vm_summary(8)}' ;;\n"""
            f"""*"--engine native"*) echo '{vm_summary(9)}' ;; esac\n"""
        )
    args = [*project, "--summary", "--native", "--min-vm-tests", "8", "--min-native-tests"]
    assert main([*args, "9"]) == 0
    output = capsys.readouterr().out
    assert "8 VM" in output and "9 native" in output
    assert main([*args, "10"]) == 1
    output = capsys.readouterr().out
    assert "native_test" in output and "Only 9 native tests passed" in output
    assert "HARNESS_NATIVE_TEST_COUNT" in output
    assert "command" not in output
    assert main([*args, "0"]) == 2
    output = capsys.readouterr().out
    assert "setup" in output and "--min-native-tests must be positive" in output


def test_summary_bounds_terminal_output(project, capsys):
    with Path(project[-1]).open("a") as script:
        script.write(
            'if [ "$1" != --version ]; then\n'
            """printf 'bad\\033[31m input %s' '""" + "x" * 800 + """' >&2\nexit 7\nfi\n"""
        )
    assert main([*project, "--summary"]) == 1
    output = capsys.readouterr().out
    assert "check" in output and "bad" in output
    assert "\x1b" not in output
    assert len(output) < 500


@pytest.mark.parametrize("name", ["probe.t1", "clock.reference 0 ticks"])
def test_summary_names_failed_test_without_source_line(project, capsys, name):
    with Path(project[-1]).open("a") as script:
        script.write(
            'case "$*" in *"--engine vm"*)\n'
            f"echo '{name} (depth 0, Direct) vm' >&2\n"
            "echo '  fail cases=1: assertion_failed: 1 != 2' >&2\n"
            "exit 1 ;; esac\n"
        )
    assert main([*project, "--summary"]) == 1
    assert f"{name} TEST_FAILED assertion_failed: 1 != 2" in capsys.readouterr().out


def test_committed_package_ignores_local_fixes(project, tmp_path, capsys, monkeypatch):
    import subprocess

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
             "-c", "commit.gpgsign=false", *args], cwd=tmp_path, text=True,
        ).strip()

    manifest = tmp_path / "demo/package.blood"
    git("init", "-q")
    git("add", "demo")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    manifest.write_text(PACKAGE.replace("[]", "[.Fs]"))
    git("commit", "-qam", "changed caps")
    head = git("rev-parse", "HEAD")
    manifest.write_text(PACKAGE)
    git("add", "demo")
    args = [*project[:5], *project[7:], "--git-base", base]
    assert main(args) == 0
    capsys.readouterr()
    assert main([*args, "--git-head", "HEAD"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["failed_stage"] == "capability_guard"
    assert report["head_commit"] == head
    assert report["base_commit"] == base
    assert report["head_tree"] == git("rev-parse", "HEAD:demo")
    assert "staged_tree" not in report
    assert main([*args, "--git-head", base, "--summary"]) == 0
    assert base[:12] in capsys.readouterr().out
    assert main([*args, "--git-head", "absent"]) == 2
    assert json.loads(capsys.readouterr().out)["failed_stage"] == "setup"
    assert main([*project, "--git-head", "HEAD"]) == 2
    assert "--git-base" in capsys.readouterr().out
    for key in ("BLOOD_TOOLCHAINS", "BLOOD_MIN_VM_TESTS", "BLOOD_MIN_NATIVE_TESTS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("BLOOD_BIN", project[-1])
    helper = subprocess.run(
        [str(PACK.parents[1] / "scripts/verify-change.sh"), "--git-head", head,
         str(manifest.parent), base, str(PACK)],
        capture_output=True, text=True,
    )
    assert helper.returncode == 1
    assert json.loads(helper.stdout)["head_tree"] == git("rev-parse", "HEAD:demo")
    assert manifest.read_text() == PACKAGE
    assert git("rev-parse", "HEAD") == head


def test_snapshot_batches_raw_git_blobs(tmp_path, monkeypatch):
    import subprocess

    from blood_agent_harness.cli import _copy_git_package

    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    files = {"empty": b"", "a\nb": b"\x00\n", "copy": b"\x00\n", "run": b"x" * 1048577}
    for name, data in files.items():
        (repo / name).write_bytes(data)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "update-index", "--chmod=+x", "run"], cwd=repo, check=True)
    (repo / "copy").write_bytes(b"unstaged")
    run = subprocess.run
    calls = []

    def record(args, **kwargs):
        if args[:2] == ["git", "cat-file"]:
            calls.append(args[2:])
        return run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", record)
    dest = tmp_path / "snapshot"
    _copy_git_package(repo, dest, 10, None)
    assert {p.name: p.read_bytes() for p in dest.iterdir()} == files
    assert (dest / "run").stat().st_mode & 0o111
    assert calls == [["--batch"]]


@pytest.mark.parametrize("response", [
    b"abc missing\n", b"def blob 0\n\n", b"abc tree 0\n\n",
    b"abc blob -1\n", b"abc blob 5\na", b"abc blob 1\nax",
])
def test_snapshot_rejects_invalid_batch(response, tmp_path):
    from io import BytesIO

    from blood_agent_harness.cli import _write_git_blob

    with pytest.raises(ValueError):
        _write_git_blob(BytesIO(response), b"abc", tmp_path / "out")


def test_branch_target_uses_unique_local_ancestor(project, tmp_path, capsys, monkeypatch):
    import subprocess

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
             "-c", "commit.gpgsign=false", *args], cwd=tmp_path, text=True,
        ).strip()

    git("init", "-q")
    git("add", "demo")
    git("commit", "-qm", "root")
    root = git("rev-parse", "HEAD")
    manifest = tmp_path / "demo/package.blood"
    manifest.write_text(PACKAGE.replace("[]", "[.Fs]"))
    git("commit", "-qam", "target changed caps")
    target = git("rev-parse", "HEAD")
    git("checkout", "-q", "--detach", root)
    git("commit", "-qm", "topic", "--allow-empty")
    head = git("rev-parse", "HEAD")
    manifest.write_text("invalid working copy")
    args = [*project[:5], *project[7:], "--git-target"]
    assert main([*args, target]) == 0
    report = json.loads(capsys.readouterr().out)
    assert (report["head_commit"], report["target_commit"], report["base_commit"]) == (
        head, target, root,
    )
    for key in ("BLOOD_TOOLCHAINS", "BLOOD_MIN_VM_TESTS", "BLOOD_MIN_NATIVE_TESTS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("BLOOD_BIN", project[-1])
    output = subprocess.check_output([
        str(PACK.parents[1] / "scripts/verify-change.sh"), "--branch", str(manifest.parent),
        target, str(PACK),
    ])
    assert json.loads(output)["target_commit"] == target
    assert main([*args, target, "--git-head", root]) == 0
    assert json.loads(capsys.readouterr().out)["head_commit"] == root
    tree = git("rev-parse", "HEAD^{tree}")
    left = git("commit-tree", tree, "-p", head, "-p", target, "-m", "left")
    right = git("commit-tree", tree, "-p", target, "-p", head, "-m", "right")
    orphan = git("commit-tree", tree, "-m", "orphan")
    for options in ([left, "--git-head", right], [orphan], ["missing"], [target, "--staged"]):
        assert main([*args, *options]) == 2
        assert json.loads(capsys.readouterr().out)["failed_stage"] == "setup"
    (tmp_path / ".git/shallow").write_text(root + "\n")
    assert main([*args, target]) == 2
    assert "shallow" in json.loads(capsys.readouterr().out)["error"]
