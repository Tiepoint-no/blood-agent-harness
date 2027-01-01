"""Run verification commands in disposable, offline Linux containers."""

import io
import re
import subprocess
import tarfile
from pathlib import Path

from .runner import BloodVerificationRunner
from .verifiers import (
    MultiLanguageVerificationRunner,
    PythonVerificationRunner,
    RustVerificationRunner,
)


class SandboxError(RuntimeError):
    """Stop instead of attributing a broken verifier to a model."""


def archive(work: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for path in work.rglob("*"):
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise SandboxError("Unexpected workspace entry")
            if path.is_file():
                tar.add(path, arcname=str(path.relative_to(work)), recursive=False)
    return buf.getvalue()


class OfflineDocker:
    def __init__(self, image):
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            raise ValueError("Use an immutable local Docker image ID")
        self.image = image

    def __call__(self, cmd, cwd, env, timeout):
        # No host volumes, network, Docker socket or parent secrets in the guest.
        args = [
            "docker",
            "run",
            "--pull=never",
            "--rm",
            "-i",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user=65534:65534",
            "--pids-limit=96",
            "--memory=1g",
            "--cpus=1",
            "--tmpfs=/tmp:rw,exec,nosuid,nodev,size=384m",
            "--env=HOME=/tmp",
            "--env=BLOOD_CACHE_DIR=/tmp/cache",
            "--env=BLOOD_TOOLCHAIN=local",
            "--env=BLOOD_TOOLCHAIN_AUTO=0",
            "--env=BLOOD_OFFLINE=1",
            "--env=CARGO_NET_OFFLINE=true",
            "--entrypoint=/bin/sh",
            self.image,
            "-ec",
            "mkdir /tmp/work && cd /tmp/work && tar -xf - || exit 125; "
            'rc=0; timeout -k 2 "$@" >/tmp/out 2>/tmp/err || rc=$?; '
            'head -c 1048576 /tmp/out; head -c 1048576 /tmp/err >&2; exit "$rc"',
            "verify",
            str(int(timeout)),
            *cmd,
        ]
        try:
            p = subprocess.run(
                args,
                input=archive(cwd) if cwd else b"\0" * 10240,
                capture_output=True,
                timeout=timeout + 15,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SandboxError("Container unavailable") from exc
        if p.returncode in (124, 125, 126, 127, 137) or p.returncode < 0:
            raise SandboxError(f"Container or verifier failed ({p.returncode})")
        return p.returncode, p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")


def isolated_verifier(pack, image):
    run = OfflineDocker(image)
    code, out, _ = run(["blood", "--version"], None, {}, 15)
    if code or out.split()[:2] != ["blood", pack.blood_version]:
        raise SandboxError("Compiler and pack differ")
    return MultiLanguageVerificationRunner(
        BloodVerificationRunner(pack, runner=run),
        rust_verifier=RustVerificationRunner(runner=run),
        python_verifier=PythonVerificationRunner(python_bin="python3", runner=run),
    )
