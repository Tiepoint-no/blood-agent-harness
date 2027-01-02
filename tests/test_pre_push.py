"""Run pre-push selection against a real, local commit graph."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "blood_agent_harness/pre_push.py"


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
             "-c", "commit.gpgsign=false", *args], cwd=tmp_path, text=True,
        ).strip()

    git("init", "-q")
    source = tmp_path / "pkg"
    source.mkdir()
    file = source / "test.blood"
    file.write_text("before")
    git("add", "pkg")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    file.write_text("after")
    git("commit", "-qam", "candidate")
    candidate = git("rev-parse", "HEAD")
    git("switch", "-qc", "target", base)
    (tmp_path / "other").touch()
    git("add", "other")
    git("commit", "-qm", "unrelated")
    return base, candidate, git("rev-parse", "HEAD")


def check(tmp_path, records, target="target", status=0):
    callback = tmp_path / "check"
    callback.write_text(f'#!/bin/sh\necho "$@"\nexit {status}\n')
    callback.chmod(0o755)
    return subprocess.run(
        [sys.executable, SCRIPT, "--target", target, "--path", "pkg", "--", callback],
        cwd=tmp_path, input=records, capture_output=True, text=True,
    )


def update(oid, destination="heads/topic"):
    return f"HEAD {oid} refs/{destination} {'0' * 40}\n"


def test_outgoing_tip_and_common_ancestor(tmp_path, repo):
    base, candidate, current = repo
    records = update(current) + update(candidate) + update(candidate, "heads/other")
    result = check(tmp_path, records)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [f"{candidate} {base}"]
    assert check(tmp_path, records, status=1).returncode == 1


def test_ignore_tags_and_deletions_without_target(tmp_path, repo):
    records = update(repo[1], "tags/v1") + update("0" * 40)
    result = check(tmp_path, records, target="absent")
    assert result.returncode == 0 and not result.stdout


def test_bad_input_and_missing_history_stop_before_callback(tmp_path, repo):
    for records in ["broken\n", update("HEAD"), update("f" * 40)]:
        result = check(tmp_path, records)
        assert result.returncode == 2 and not result.stdout
    assert check(tmp_path, update(repo[1]), target="missing").returncode == 2


def test_real_push_blocks_other_branch_before_remote_update(tmp_path, repo):
    import shlex

    base, candidate, _ = repo
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
    hook = tmp_path / "hooks/pre-push"
    hook.parent.mkdir()
    command = shlex.join([
        sys.executable, str(SCRIPT), "--target", "target", "--path", "pkg", "--", "./check",
    ])
    hook.write_text(f"#!/bin/sh\nexec {command}\n")
    hook.chmod(0o755)
    callback = tmp_path / "check"
    callback.write_text('#!/bin/sh\necho "$@" > observed\nexit 1\n')
    callback.chmod(0o755)
    result = subprocess.run(
        ["git", "-c", "core.hooksPath=hooks", "push", str(remote),
         f"{candidate}:refs/heads/topic"], cwd=tmp_path, capture_output=True,
    )
    assert result.returncode != 0
    assert (tmp_path / "observed").read_text().split() == [candidate, base]
    assert not subprocess.check_output(["git", "for-each-ref"], cwd=remote)


def test_revision_expressions_and_nonbreaking_spaces(tmp_path, repo):
    base, candidate, _ = repo
    for source in ("HEAD^{/fix a regression}", "refs/heads/feature\u00a0one"):
        record = f"{source} {candidate} refs/heads/topic\u00a0one {'0' * 40}\n"
        result = check(tmp_path, record)
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == f"{candidate} {base}"
