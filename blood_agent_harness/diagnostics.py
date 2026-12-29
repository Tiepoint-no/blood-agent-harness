"""Structured diagnostic parsing and token-budgeted repair compression."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .models import Diagnostic

DEFAULT_DIAGNOSTICS_MAP: tuple[dict[str, str], ...] = (
    {
        "pattern": r"&mut\b",
        "code": "BLOOD_SYNTAX_MUT",
        "hint": "Blood passes mutable arguments as call-site `mut name`, not `&mut name`.",
    },
    {
        "pattern": r"\b(?:Some|None|Ok|Err)\s*\(|\bNone\b",
        "code": "BLOOD_SYNTAX_ENUM_DOT",
        "hint": (
            "Blood enum variants require a leading dot: `.Some(x)`, `.None`, `.Ok(x)`, `.Err(e)`."
        ),
    },
    {
        "pattern": r"\bResult\s*<",
        "code": "BLOOD_EFFECT_FAILS",
        "hint": (
            "Blood uses typed `fails { ErrorType }` clauses with `fail`, `try`, `?`, "
            "and `catch { ... }`, not Rust `Result<T, E>`."
        ),
    },
    {
        "pattern": r"needs\s*\{|missing capability|effect|undeclared.*needs",
        "code": "BLOOD_EFFECT_NEEDS",
        "hint": (
            "Declare required ambient effects in the function signature "
            "(`needs { std.sys.Fs }`) without widening package.blood caps."
        ),
    },
    {
        "pattern": r"unhandled.*fail|fails\s*\{|cannot propagate",
        "code": "BLOOD_EFFECT_UNHANDLED_FAIL",
        "hint": (
            "Either propagate with `?` and list the error in `fails { ... }`, "
            "inspect with `try expr`, or handle with `catch { ... }`."
        ),
    },
    {
        "pattern": r"\bmatch\b|\buse\s+std::",
        "code": "BLOOD_SYNTAX_RUST_TRANSFER",
        "hint": (
            "Blood uses `namespace`, dotted `std.*` paths (no `use std::`), "
            "and `is` / `catch` pattern matching."
        ),
    },
)

_TEXT_DIAG_RE = re.compile(
    r"^(?P<file>[^\s:]+\.blood):(?P<line>\d+)(?::(?P<col>\d+))?:\s*"
    r"(?:(?P<sev>error|warning|note)(?:\[(?P<code>[^\]]+)\])?:\s*)?(?P<msg>.+)$",
    re.IGNORECASE,
)


def _safe_int(value: Any, default: int = 0) -> int:
    if type(value) is bool or value is None:
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return default


def load_diagnostics_map(path: Path | None) -> tuple[dict[str, str], ...]:
    """Load error-pattern -> hint mappings from JSON, falling back to defaults."""
    if path is None or not path.is_file():
        return DEFAULT_DIAGNOSTICS_MAP
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("diagnostics_map JSON must be a list of objects")
    entries: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict) or "pattern" not in item or "hint" not in item:
            raise ValueError("diagnostics_map entry must include 'pattern' and 'hint'")
        entries.append(
            {
                "pattern": str(item["pattern"]),
                "code": str(item.get("code", "")),
                "hint": str(item["hint"]),
            }
        )
    return tuple(entries)


def _match_hint(
    message: str,
    code: str,
    source_line: str,
    diagnostics_map: Sequence[Mapping[str, str]],
) -> str:
    combined = f"{code} {message} {source_line}"
    for rule in diagnostics_map:
        rule_code = rule.get("code", "")
        if rule_code and code and rule_code.lower() == code.lower():
            return rule["hint"]
        if re.search(rule["pattern"], combined, re.IGNORECASE):
            return rule["hint"]
    return ""


def _parse_json_diagnostics(
    raw_text: str,
    diagnostics_map: Sequence[Mapping[str, str]],
) -> list[Diagnostic] | None:
    stripped = raw_text.strip()
    if not stripped or stripped[0] not in "[{":
        return None
    try:
        parsed: Any = json.loads(stripped)
    except json.JSONDecodeError:
        return None

    items: list[dict[str, Any]]
    if isinstance(parsed, list):
        items = [x for x in parsed if isinstance(x, dict)]
    elif isinstance(parsed, dict):
        nested = None
        for key in ("diagnostics", "errors", "findings"):
            if isinstance(parsed.get(key), list):
                nested = parsed[key]
                break
        if nested is not None:
            items = [x for x in nested if isinstance(x, dict)]
        elif "message" in parsed:
            items = [parsed]
        else:
            return None
    else:
        return None

    results: list[Diagnostic] = []
    for entry in items:
        file_name = str(entry.get("file") or entry.get("path") or "<unknown>")
        span = entry.get("span")
        span_dict = span if isinstance(span, dict) else {}
        line = _safe_int(
            entry.get("line") if entry.get("line") is not None else span_dict.get("line")
        )
        col_raw = entry.get("column")
        if col_raw is None:
            col_raw = entry.get("col")
        if col_raw is None:
            col_raw = span_dict.get("col")
        col = _safe_int(col_raw)
        severity = str(entry.get("severity") or entry.get("level") or "error").lower()
        code = str(entry.get("code") or entry.get("id") or "")
        message = str(entry.get("message") or "").strip()
        if not message:
            continue
        hint = str(entry.get("hint") or "").strip() or _match_hint(
            message, code, "", diagnostics_map
        )
        results.append(
            Diagnostic(
                file=file_name,
                line=line,
                column=col,
                severity=severity,
                code=code,
                message=message,
                hint=hint,
            )
        )
    return results


def parse_diagnostics(
    stdout: str,
    stderr: str,
    *,
    workspace: Path | None = None,
    diagnostics_map: Sequence[Mapping[str, str]] = DEFAULT_DIAGNOSTICS_MAP,
) -> tuple[Diagnostic, ...]:
    """Parse JSON or text diagnostics from Blood CLI output."""
    for stream in (stdout, stderr):
        parsed_json = _parse_json_diagnostics(stream, diagnostics_map)
        if parsed_json:
            return tuple(parsed_json)

    found: list[Diagnostic] = []
    combined = "\n".join(part for part in (stdout, stderr) if part)
    for raw_line in combined.splitlines():
        line = raw_line.strip()
        match = _TEXT_DIAG_RE.match(line)
        if not match:
            continue
        file_name = match.group("file")
        line_no = int(match.group("line"))
        col_no = int(match.group("col") or 0)
        severity = (match.group("sev") or "error").lower()
        code = match.group("code") or ""
        message = match.group("msg").strip()
        src_line = _read_source_line(workspace, file_name, line_no)
        hint = _match_hint(message, code, src_line, diagnostics_map)
        found.append(
            Diagnostic(
                file=file_name,
                line=line_no,
                column=col_no,
                severity=severity,
                code=code,
                message=message,
                hint=hint,
            )
        )

    if not found and combined.strip():
        first_line = combined.strip().splitlines()[0][:240]
        hint = _match_hint(first_line, "", "", diagnostics_map)
        found.append(
            Diagnostic(
                file="<stderr>",
                line=0,
                column=0,
                severity="error",
                code="",
                message=first_line,
                hint=hint,
            )
        )
    return tuple(found)


def _read_source_line(workspace: Path | None, rel_file: str, line_no: int) -> str:
    if workspace is None or line_no <= 0:
        return ""
    candidate = (workspace / rel_file).resolve()
    try:
        candidate.relative_to(workspace.resolve())
    except ValueError:
        return ""
    if not candidate.is_file():
        return ""
    lines = candidate.read_text(encoding="utf-8", errors="ignore").splitlines()
    if 1 <= line_no <= len(lines):
        return lines[line_no - 1]
    return ""


def compress_diagnostics(
    diagnostics: tuple[Diagnostic, ...],
    *,
    workspace: Path | None = None,
    max_items: int = 8,
    context_radius: int = 3,
    max_chars: int = 3200,
) -> str:
    """Format diagnostics with minimal surrounding source lines for model repair turns."""
    if not diagnostics:
        return "No structured diagnostics emitted."

    blocks: list[str] = []
    for diag in diagnostics[:max_items]:
        loc = f"{diag.file}:{diag.line}" + (f":{diag.column}" if diag.column else "")
        code_tag = f"[{diag.code}] " if diag.code else ""
        header = f"- {loc} ({diag.severity}) {code_tag}{diag.message}"
        parts = [header]
        if diag.hint:
            parts.append(f"  Hint: {diag.hint}")
        if workspace is not None and diag.line > 0:
            snippet = _read_context_window(workspace, diag.file, diag.line, context_radius)
            if snippet:
                parts.append(snippet)
        blocks.append("\n".join(parts))

    if len(diagnostics) > max_items:
        blocks.append(f"... ({len(diagnostics) - max_items} additional diagnostics omitted)")

    rendered = "\n".join(blocks)
    if len(rendered) > max_chars:
        return rendered[: max_chars - 24].rstrip() + "\n... [truncated]"
    return rendered


def _read_context_window(
    workspace: Path,
    rel_file: str,
    line_no: int,
    radius: int,
) -> str:
    candidate = (workspace / rel_file).resolve()
    try:
        candidate.relative_to(workspace.resolve())
    except ValueError:
        return ""
    if not candidate.is_file():
        return ""
    lines = candidate.read_text(encoding="utf-8", errors="ignore").splitlines()
    start = max(1, line_no - radius)
    end = min(len(lines), line_no + radius)
    rendered = []
    for idx in range(start, end + 1):
        marker = ">" if idx == line_no else " "
        rendered.append(f"  {marker} {idx:4d} | {lines[idx - 1]}")
    return "\n".join(rendered)
