"""Resumable single-model evaluation. Authentication belongs to the external client."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .benchmark import load_tasks, summarize_attempts
from .models import AttemptResult, BenchmarkTask, ToolchainPack
from .pack import atomic_write_text, load_pack, sha256_file
from .runner import RepairLoop
from .sandbox import SandboxError, isolated_verifier

CELLS = {
    "raw_t1": ("raw", 1, "all"),
    "compact_t1": ("compact", 1, "blood"),
    "compact_t4": ("compact", 4, "all"),
}


class Interrupted(RuntimeError):
    """Stop the run without turning service failures into model scores."""


class OutputLimit(RuntimeError):
    """The client explicitly identified a length-limited completion."""


LIMIT_MESSAGE = "Response truncated at max_tokens"


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def save(path, data):
    atomic_write_text(path, encode({"data": data, "sha256": digest(data)}) + "\n")


def read(path):
    record = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict) or record.get("sha256") != digest(record.get("data")):
        raise ValueError(f"Corrupt checkpoint: {path}")
    return record["data"]


class Service:
    def __init__(self, client, role, model, required, tokens, *, record_limit=False):
        self.client = client
        self.model = model
        self.role = role
        self.tokens = tokens
        self.required = sorted(set([model, *required]))
        self.record_limit = record_limit
        self.identity = dict(
            model=model, role=role, required=self.required, tokens=tokens, record_limit=record_limit
        )

    def invoke(self, args, data=None):
        try:
            p = subprocess.run(
                [self.client, *args],
                input=encode(data) if data is not None else "",
                text=True,
                capture_output=True,
                timeout=260,
                check=False,
            )
            if p.returncode:
                message = p.stderr.strip().partition(": ")[2]
                if message == LIMIT_MESSAGE and data is not None and not p.stdout.strip():
                    if self.record_limit:
                        raise OutputLimit
                    raise Interrupted("Client reported output limit")
                if message == "Pair unavailable or reloading":
                    raise Interrupted("Required model roster unavailable")
                if message == "Gateway transport or credential unavailable":
                    raise Interrupted("Client transport or enrollment unavailable")
                status = re.search(r"HTTP (\d{3})\b", p.stderr)
                reason = status[0] if status else f"client exit {p.returncode}"
                raise Interrupted(f"Gateway unavailable ({reason})")
            return json.loads(p.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            raise Interrupted("Client timed out or returned invalid data") from exc

    def ready(self):
        rows = self.invoke(["models"])
        if not (
            isinstance(rows, list)
            and all(isinstance(s, str) for s in rows)
            and len(set(rows)) == len(rows)
            and set(self.required) <= set(rows)
        ):
            raise Interrupted("Required model roster unavailable")

    def complete(self, messages):
        data = self.invoke([self.role, "--json"], dict(messages=messages, max_tokens=self.tokens))
        try:
            (choice,) = data["choices"]
            message = choice["message"]
            text = message["content"]
            if (
                data["model"] != self.model
                or choice["finish_reason"] != "stop"
                or message["role"] != "assistant"
                or message.get("tool_calls")
                or not isinstance(text, str)
                or not text.strip()
            ):
                raise Interrupted("Incomplete answer or unexpected model")
            return text
        except (TypeError, KeyError, ValueError, AttributeError) as exc:
            raise Interrupted("Invalid response") from exc


class CheckpointClient:
    """Rebuild partial trials from saved answers, validating each prompt before reuse."""

    def __init__(self, directory, service, key, language):
        self.directory = directory
        self.service = service
        self.model_name = service.model
        self.key = key
        self.language = language
        self.turn = 0

    def complete(self, messages):
        self.turn += 1
        path = self.directory / f"turn-{self.turn}.json"
        # Companion test output may contain protected assertions. Keep it local.
        if self.language != "blood" and self.turn > 1:
            messages = [dict(m) for m in messages]
            for m in messages[3::2]:
                if m["content"].startswith("Verification failed"):
                    m["content"] = (
                        m["content"].splitlines()[0]
                        + "\nCheck the public contract and return complete editable files."
                    )
        request = digest([self.key, self.turn, messages])
        if path.exists():
            try:
                row = read(path)
            except ValueError as exc:
                raise Interrupted("Corrupt turn checkpoint") from exc
            if row["request"] != request:
                raise Interrupted("Prompt changed while restoring a trial")
            if row.get("limit") is True:
                raise ValueError(LIMIT_MESSAGE)
            return row["reply"]
        try:
            reply = self.service.complete(messages)
        except OutputLimit as exc:
            save(path, dict(request=request, limit=True))
            # The repair loop terminates a malformed answer without a retry.
            raise ValueError(LIMIT_MESSAGE) from exc
        except (ValueError, TimeoutError) as exc:
            raise Interrupted("Client unavailable") from exc
        try:
            save(path, dict(request=request, reply=reply))
        except (OSError, ValueError) as exc:
            raise Interrupted("Could not checkpoint response") from exc
        return reply


class CheckedVerifier:
    """A broken verifier must not trigger another repair turn."""

    def __init__(self, verifier):
        self.blood_verifier = verifier

    def verify_workspace(self, workspace, **kwargs):
        report = self.blood_verifier.verify_workspace(workspace, **kwargs)
        if report.failure_bucket == "timeout_or_transport":
            raise SandboxError("Verification unavailable")
        return report


@dataclass
class Matrix:
    root: Path
    tasks: tuple[BenchmarkTask, ...]
    pack: ToolchainPack
    service: Service
    verifier: object
    pin: str

    def run(self, cells):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.root / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            manifest = {
                "schema": 1,
                "pin": self.pin,
                "service": self.service.identity,
                "pack": self.pack.pack_sha256,
                "cells": CELLS,
                "tasks": [[t.task_id, digest(t.to_dict())] for t in self.tasks],
            }
            path = self.root / "manifest.json"
            if path.exists():
                if digest(read(path)) != digest(manifest):
                    raise ValueError("Run configuration changed. Choose a new output directory.")
            elif any(p.name != ".lock" for p in self.root.iterdir()):
                raise ValueError("Refusing to overwrite an unrecognized run")
            else:
                save(path, manifest)
            for cell in cells:
                self.run_cell(cell, digest(manifest))

    def run_cell(self, cell, fingerprint):
        tier, turns, language = CELLS[cell]
        tasks = [t for t in self.tasks if language == "all" or t.language == language]
        if not tasks:
            raise ValueError(f"No tasks for {cell}")
        ready = False
        attempts, trajectories = [], []
        for i, task in enumerate(tasks, 1):
            directory = self.root / cell / f"{i:04d}"
            key = digest([fingerprint, cell, task.task_id])
            result = directory / "result.json"
            if not result.exists():
                if not ready:
                    self.service.ready()
                    ready = True
                client = CheckpointClient(directory, self.service, key, task.language)
                loop = RepairLoop(
                    pack=self.pack,
                    verifier=CheckedVerifier(self.verifier),
                    client=client,
                    skill_tier=tier,
                    max_turns=turns,
                )
                with tempfile.TemporaryDirectory() as work:
                    outcome = loop.run_task(task, Path(work))
                if any(a.failure_bucket == "timeout_or_transport" for a in outcome.attempts):
                    raise Interrupted(f"Verification interrupted at {task.task_id}")
                save(
                    result,
                    dict(
                        key=key,
                        attempts=[a.to_dict() for a in outcome.attempts],
                        trajectories=[t.to_dict() for t in outcome.trajectories],
                    ),
                )
                print(
                    self.service.model,
                    cell,
                    f"{i}/{len(tasks)}",
                    task.task_id,
                    outcome.final_attempt.failure_bucket,
                    flush=True,
                )
            data = read(result)
            if data["key"] != key or not 1 <= len(data["attempts"]) <= turns:
                raise ValueError("Trial does not match run")
            attempts.extend(AttemptResult(**a) for a in data["attempts"])
            trajectories.extend(data["trajectories"])
        summary = summarize_attempts(attempts)
        if summary.total_tasks != len(tasks):
            raise ValueError("Incomplete cell")
        atomic_write_text(
            self.root / f"{cell}.trajectories.jsonl",
            "".join(encode(t) + "\n" for t in trajectories),
        )
        atomic_write_text(
            self.root / f"{cell}.summary.json",
            encode(
                dict(
                    model=self.service.model,
                    cell=cell,
                    tier=tier,
                    language=language,
                    max_turns=turns,
                    blood_version=self.pack.blood_version,
                    pack_sha256=self.pack.pack_sha256,
                    run_sha256=fingerprint,
                    output_limited=sum(
                        any(
                            d["message"] == LIMIT_MESSAGE
                            and d["code"] == "PROTOCOL_MALFORMED_RESPONSE"
                            for d in t["diagnostics"]
                        )
                        for t in trajectories
                    ),
                    summary=summary.to_dict(),
                )
            )
            + "\n",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("tasks-dir", "pack", "image", "client", "model", "role", "output"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--require-model", action="append", default=[])
    parser.add_argument("--cells", nargs="+", choices=CELLS, default=list(CELLS))
    parser.add_argument("--record-output-limit", action="store_true")
    parser.add_argument("--max-tokens", type=int, default=4096)
    args = parser.parse_args()
    client = shutil.which(args.client)
    if not client or args.role.startswith("-") or args.max_tokens < 1:
        parser.error("Invalid client, role or token limit")
    tasks = load_tasks(Path(args.tasks_dir))
    pack = load_pack(Path(args.pack))
    if any(t.language == "blood" and t.blood_version != pack.blood_version for t in tasks):
        parser.error("Task and pack versions differ")
    service = Service(
        client,
        args.role,
        args.model,
        args.require_model,
        args.max_tokens,
        record_limit=args.record_output_limit,
    )
    sources = {p.name: sha256_file(p) for p in Path(__file__).parent.glob("*.py")}
    pin = digest([sources, os.path.realpath(client), sha256_file(Path(client)), args.image])
    verifier = isolated_verifier(pack, args.image)
    matrix = Matrix(Path(args.output), tasks, pack, service, verifier, pin)
    try:
        matrix.run(args.cells)
    except (Interrupted, SandboxError) as exc:
        parser.exit(2, f"Interrupted: {exc}. Check readiness before manually resuming.\n")


if __name__ == "__main__":
    main()
