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


def test_git_change_workflow(project, tmp_path):
    import os
    import subprocess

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

    assert verify("HEAD").returncode == 0
    assert verify("missing-ref").returncode == 2
    (tmp_path / "demo/package.blood").write_text(PACKAGE.replace("[]", "[.Fs]"))
    result = verify("HEAD")
    assert result.returncode == 1
    assert json.loads(result.stdout)["failed_stage"] == "capability_guard"
