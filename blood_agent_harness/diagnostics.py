"""Structured diagnostic parsing, telemetry stripping, and repair compression."""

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
        "pattern": r"\blet\s+mut\b",
        "code": "BLOOD_SYNTAX_LET_MUT",
        "hint": (
            "Remove `mut` after `let`: Blood local bindings are mutable by default "
            "(`let i: u64 = 0; i += 1`)."
        ),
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
        "pattern": (
            r"needs\s*\{|missing capability|effect(?!s?\.blood\b)|"
            r"undeclared.*needs|service_wiring"
        ),
        "code": "BLOOD_EFFECT_NEEDS",
        "hint": (
            "Declare required ambient effects after `-> ReturnType` (`needs { std.sys.Fs }`) "
            "without widening package.blood caps."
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
        "pattern": r"\bVec\.new\s*<|\[0\s*;",
        "code": "BLOOD_SYNTAX_VEC",
        "hint": (
            "Construct vectors with `[]` (annotated `let v: Vec<T> = []`) or "
            "`Vec.filled(n, 0)`, not `Vec.new<T>()` or `[0; n]`."
        ),
    },
    {
        "pattern": r"(?:[=(,{]\s*)\|\s*[A-Za-z_][A-Za-z0-9_]*\s*\|",
        "code": "BLOOD_SYNTAX_CLOSURE",
        "hint": "Blood closures use brace arrow syntax `{ x => x.ok }`, not Rust `|x| x.ok`.",
    },
    {
        "pattern": r"\bas\s+(?:u8|u16|u32|u64|i8|i16|i32|i64|f32|f64|usize)\b",
        "code": "BLOOD_SYNTAX_CAST",
        "hint": "Use explicit conversion methods like `x.to_u64()` instead of Rust `as` casts.",
    },
    {
        "pattern": r"\bmatch\b|\buse\s+std::|\bu64::MAX\b",
        "code": "BLOOD_SYNTAX_RUST_TRANSFER",
        "hint": (
            "Blood uses `namespace`, dotted `std.*` paths (`std.u64.MAX`, no `use std::`), "
            "and `is` / `catch` pattern matching."
        ),
    },
    {
        "pattern": r"const.*pattern|binds.*local|7118",
        "code": "BLOOD_V026_CONST_PATTERN",
        "hint": (
            "In Blood 0.0.26+, `{ CONST }` in patterns binds a local variable; "
            "write `{ CONST: CONST }` to match a constant or unit variant."
        ),
    },
    {
        "pattern": r"std\.tape|Deterministic|engine.*vm|requires vm|MemFs|host effect",
        "code": "BLOOD_ENGINE_MISMATCH",
        "hint": (
            "Seeded `std.tape` and `Deterministic` tests require `--engine vm`; "
            "host-effect tests (`Fs`, `Stdio`, `MemFs`) require `--engine native`."
        ),
    },
    {
        "pattern": r"block comments|/\*",
        "code": "BLOOD_SYNTAX_BLOCK_COMMENT",
        "hint": "Blood has no `/* ... */` block comments; use `//` line comments only.",
    },
    {
        "pattern": r"\bstd\.str\b",
        "code": "BLOOD_STDLIB_NO_STD_STR",
        "hint": (
            "Blood has no `std.str` module; use string methods "
            "(`s.len()`, `s.contains(sub)`, `s.split(sep)`, `s.trim()`) or `std.text.*`."
        ),
    },
    {
        "pattern": r"view_escapes|lent local|inline slot borrow",
        "code": "BLOOD_V030_VIEW_ESCAPES",
        "hint": (
            "In Blood 0.0.30+, do not rebind a lent local while an inline slot borrow "
            "is live, and do not return or store a `view buf<T>` derived from a lent local; "
            "copy or materialize owned data instead."
        ),
    },
    {
        "pattern": r"\b(?:pub|priv)\s+impl\b|privacy_violation.*\b(?:priv|pub)\s+impl\b",
        "code": "BLOOD_V029_IMPL_VISIBILITY",
        "hint": (
            "In Blood 0.0.29+, omit `pub` on `impl` blocks and methods (`pub impl` is a "
            "syntax error), and omit `priv` on an `impl` with an all-public head."
        ),
    },
)

_TELEMETRY_KEYS: frozenset[str] = frozenset({"work", "causes", "answers", "head", "roots"})
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_INFRA_ERR_RE = re.compile(
    r"executable not found|blood_not_found|could not start clang|lld-link|"
    r"command timed out|no such file or directory: ['\"]?blood|"
    r"(?:blood|error):\s+toolchain\s+\S+\s+is not installed|"
    r"run\s+[`'\"]?blood toolchain install|"
    r"older than the minimum allowed checkout pin",
    re.IGNORECASE,
)

_TEXT_DIAG_RE = re.compile(
    r"^(?P<file>[^\s:]+\.blood):(?P<line>\d+)(?::(?P<col>\d+))?:\s*"
    r"(?:(?P<sev>error|warning|note)(?:\[(?P<code>[^\]]+)\])?:\s*)?(?P<msg>.+)$",
    re.IGNORECASE,
)
_QUERY_V2_HEADER_RE = re.compile(
    r"^\[(?P<stage>[^\]]+)\]\s+(?:rejected\s+)?(?P<code>[A-Za-z0-9_.-]+):\s*(?P<rest>.+)$"
)
_QUERY_V2_AT_LOC_RE = re.compile(
    r"(?<=\s)at\s+(?P<file>[^\s:()]+):(?P<line>\d+):(?P<col>\d+)(?:\s+\(expr\s+\d+\))?$"
)
_QUERY_V2_ARROW_LOC_RE = re.compile(r"^\s*-->\s*(?P<file>[^\s:]+):(?P<line>\d+):(?P<col>\d+)\s*$")
_QUERY_V2_SNIPPET_RE = re.compile(r"^\s*\d+\s*\|\s*(?P<src>.+)$")
_BLOOD_TEST_HEADER_RE = re.compile(
    r"^(?P<test>[A-Za-z_].*?)[ \t]\(depth\s+\d+,[^)]+\)\s+(?:vm|native)\b"
)
_BLOOD_TEST_FAIL_RE = re.compile(r"^\s+(?:fail(?:\s+cases=\d+)?|refused):\s*(?P<reason>.+)$")


def strip_ansi(text: str) -> str:
    """Remove ANSI escape sequences from CLI output."""
    return _ANSI_RE.sub("", text)


def is_infrastructure_failure(exit_code: int, stdout: str, stderr: str) -> bool:
    """Return True when failure comes from host/toolchain setup rather than model code."""
    if exit_code in (124, 126, 127):
        return True
    combined = strip_ansi(f"{stdout}\n{stderr}")
    return bool(_INFRA_ERR_RE.search(combined))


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


_TRAILING_FILE_SUFFIX_RE = re.compile(r"\s*\([^()\s]+\.blood\)\s*$")
_STRIP_STR_COMMENT_RE = re.compile(r'"(?:\\.|[^"\\])*"?|//.*')


def _match_hint(
    message: str,
    code: str,
    source_line: str,
    diagnostics_map: Sequence[Mapping[str, str]],
) -> str:
    # Exact pack codes and compiler failures outrank incidental matches in paths or source.
    for rule in diagnostics_map:
        rule_code = rule.get("code", "")
        if rule_code and code and rule_code.lower() == code.lower():
            return rule["hint"]
    if code == "view_escapes":
        return (
            "Keep the signature. Before returning or storing borrowed data, use "
            ".to_owned() for a view, .to_vec() for a [T] slice, or .clone() for a "
            "str or borrowed value, e.g. items[i].clone()."
        )
    if code == "old_syntax" and "`let mut`" in message:
        return "Use plain `let` for every local. Locals are mutable by default."
    if code == "type_mismatch" and "found `()`" in message and re.match(r"\s*while\b", source_line):
        return (
            "A while loop yields (). Return the required value after the loop. "
            "Check the state after the last update."
        )
    if code == "unbound_name" and re.match(r"std\.(?:text|num)\.u64_to_str\b", message):
        return 'Format a decimal with interpolation: let text = "$n"'
    if code == "dot_call" and message.startswith("no method `.slice` on `str`"):
        return "Use s[a..b] with byte offsets at UTF-8 boundaries."

    clean_message = _TRAILING_FILE_SUFFIX_RE.sub("", message)
    combined = f"{code} {clean_message} {source_line}"
    for rule in diagnostics_map:
        if re.search(rule["pattern"], combined, re.IGNORECASE):
            return rule["hint"]
    stripped_line = _STRIP_STR_COMMENT_RE.sub(" ", source_line)
    if re.search(r"\?\?\s*catch\b", stripped_line):
        return (
            "Do not combine `??` with `catch`. Handle fallible calls directly in "
            "`catch { ... }`; `??` is only for `Option<T>`."
        )
    return ""


def _parse_query_v2_string(
    raw_entry: str,
    workspace: Path | None,
    diagnostics_map: Sequence[Mapping[str, str]],
) -> Diagnostic | None:
    clean = strip_ansi(raw_entry).strip()
    if not clean:
        return None
    lines = clean.splitlines()
    first_line = lines[0].strip()
    header_match = _QUERY_V2_HEADER_RE.match(first_line)
    if header_match:
        code = header_match.group("code").strip()
        message = header_match.group("rest").strip()
    else:
        code = ""
        message = first_line

    file_name = "<unknown>"
    line_no = 0
    col_no = 0
    at_match = _QUERY_V2_AT_LOC_RE.search(message)
    if at_match:
        file_name = at_match.group("file")
        line_no = int(at_match.group("line"))
        col_no = int(at_match.group("col"))
        message = message[: at_match.start()].rstrip()

    src_line = ""
    for extra in lines[1:]:
        if file_name == "<unknown>":
            arrow = _QUERY_V2_ARROW_LOC_RE.match(extra)
            if arrow:
                file_name = arrow.group("file")
                line_no = int(arrow.group("line"))
                col_no = int(arrow.group("col"))
                continue
        if not src_line:
            snip = _QUERY_V2_SNIPPET_RE.match(extra)
            if snip:
                src_line = snip.group("src").strip()

    if not src_line and file_name != "<unknown>" and line_no > 0:
        src_line = _read_source_line(workspace, file_name, line_no)

    hint = _match_hint(message, code, src_line, diagnostics_map)
    return Diagnostic(
        file=file_name,
        line=line_no,
        column=col_no,
        severity="error",
        code=code,
        message=message,
        hint=hint,
    )


def _parse_blood_test_failures(
    combined: str,
    diagnostics_map: Sequence[Mapping[str, str]],
) -> list[Diagnostic]:
    results: list[Diagnostic] = []
    seen: set[tuple[str, str]] = set()
    current_test = ""
    for raw_line in combined.splitlines():
        if not raw_line.strip():
            continue
        header = _BLOOD_TEST_HEADER_RE.match(raw_line.strip())
        if header:
            current_test = header.group("test")
            continue
        if not raw_line[0].isspace():
            current_test = ""
            continue
        fail_match = _BLOOD_TEST_FAIL_RE.match(raw_line)
        if fail_match:
            reason = fail_match.group("reason").strip()
            test_name = current_test or "<test>"
            key = (test_name, reason)
            if key in seen:
                continue
            seen.add(key)
            results.append(
                Diagnostic(
                    file=test_name,
                    line=0,
                    column=0,
                    severity="error",
                    code="TEST_FAILED",
                    message=reason,
                    hint=_match_hint(reason, "TEST_FAILED", "", diagnostics_map),
                )
            )
    return results


def _parse_json_diagnostics(
    raw_text: str,
    diagnostics_map: Sequence[Mapping[str, str]],
    *,
    workspace: Path | None = None,
) -> list[Diagnostic] | None:
    stripped = strip_ansi(raw_text).strip()
    if not stripped or stripped[0] not in "[{":
        return None
    try:
        parsed: Any = json.loads(stripped)
    except json.JSONDecodeError:
        return None

    # Strip noisy Blood compiler telemetry blocks (inspired by blood-preflight)
    if isinstance(parsed, dict):
        parsed = {k: v for k, v in parsed.items() if k not in _TELEMETRY_KEYS}

    items: list[Any]
    if isinstance(parsed, list):
        items = [x for x in parsed if isinstance(x, (dict, str))]
    elif isinstance(parsed, dict):
        nested = None
        for key in ("diagnostics", "errors", "findings"):
            if isinstance(parsed.get(key), list):
                nested = parsed[key]
                break
        if nested is not None:
            items = [x for x in nested if isinstance(x, (dict, str))]
        elif "message" in parsed:
            items = [parsed]
        else:
            return None
    else:
        return None

    results: list[Diagnostic] = []
    seen_keys: set[tuple[str, int, int, str, str]] = set()
    for entry in items:
        if isinstance(entry, str):
            diag = _parse_query_v2_string(entry, workspace, diagnostics_map)
            if diag is None:
                continue
            dedup_key = (diag.file, diag.line, diag.column, diag.code, diag.message)
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            results.append(diag)
            continue

        span = entry.get("span")
        span_dict = span if isinstance(span, dict) else {}
        file_name = str(
            entry.get("file") or entry.get("path") or span_dict.get("file") or "<unknown>"
        )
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
        code = str(entry.get("code") or entry.get("id") or entry.get("rule") or "")
        message = strip_ansi(str(entry.get("message") or "")).strip()
        if not message:
            continue
        dedup_key = (file_name, line, col, code, message)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)
        raw_snippet = span_dict.get("snippet")
        src_line = strip_ansi(raw_snippet) if isinstance(raw_snippet, str) else ""
        if not src_line and file_name != "<unknown>" and line > 0:
            src_line = _read_source_line(workspace, file_name, line)
        raw_hint = entry.get("hint")
        if not isinstance(raw_hint, str) or not raw_hint.strip():
            raw_hint = entry.get("suggestion")
        explicit_hint = strip_ansi(raw_hint).strip() if isinstance(raw_hint, str) else ""
        hint = explicit_hint or _match_hint(message, code, src_line, diagnostics_map)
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
        parsed_json = _parse_json_diagnostics(stream, diagnostics_map, workspace=workspace)
        if parsed_json:
            return tuple(parsed_json)

    found: list[Diagnostic] = []
    combined = strip_ansi("\n".join(part for part in (stdout, stderr) if part))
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

    if not found:
        found.extend(_parse_blood_test_failures(combined, diagnostics_map))

    # Older packs invoke plain check. Its compiler diagnostics have the same
    # multiline layout as the strings inside a query-v2 JSON envelope.
    if not found:
        header = r"^\[[^\]\n]+\] (?:rejected |unsupported ownership:)"
        for block in re.split(f"(?={header})", combined, flags=re.MULTILINE):
            if not re.match(header, block):
                continue
            diag = _parse_query_v2_string(block, workspace, diagnostics_map)
            if diag is not None:
                found.append(diag)

    if not found and combined.strip():
        meaningful = [
            ln.strip()
            for ln in combined.splitlines()
            if ln.strip() and not ln.strip().startswith("query-v2 test ")
        ]
        excerpt = " | ".join(meaningful[:6])[:600] if meaningful else combined.strip()[:240]
        hint = _match_hint(excerpt, "", "", diagnostics_map)
        found.append(
            Diagnostic(
                file="<stderr>",
                line=0,
                column=0,
                severity="error",
                code="",
                message=excerpt,
                hint=hint,
            )
        )
    return tuple(found)


def _read_source_line(workspace: Path | None, rel_file: str, line_no: int) -> str:
    if workspace is None or line_no <= 0 or "\x00" in rel_file:
        return ""
    try:
        candidate = (workspace / rel_file).resolve()
        candidate.relative_to(workspace.resolve())
        if not candidate.is_file():
            return ""
        lines = candidate.read_text(encoding="utf-8", errors="ignore").splitlines()
    except (ValueError, OSError):
        return ""
    if 1 <= line_no <= len(lines):
        return lines[line_no - 1]
    return ""


def blood_test_feedback(diagnostics: tuple[Diagnostic, ...], prompt: str) -> str:
    """Keep raw test output in the trajectory. Repeat only public contract labels."""
    messages = []
    public_reason_failed = False
    for diag in diagnostics:
        if diag.code != "TEST_FAILED":
            continue
        mismatch = re.fullmatch(r'assertion_failed: .* != ("[a-zA-Z0-9_]+")', diag.message)
        if mismatch and mismatch[1] in prompt:
            message = (
                f"Test assertion failed. Check the branch requiring reason {mismatch[1]} "
                "and its precedence over other failures."
            )
            public_reason_failed = True
        elif diag.message == "integer_overflow":
            message = (
                "Integer overflow. Check bounds before arithmetic, including intermediate "
                "products and unsigned differences. Compare the addend with the remaining "
                "capacity before adding. For unsigned a, b and available room, "
                "check b != 0 && a > room / b before multiplying. Clamping later is too late."
            )
        elif diag.message == "bounds_check":
            message = (
                "Index out of bounds. Check each index against the current length before "
                "access, especially after advancing a cursor or removing an element."
            )
        elif re.fullmatch(r"assertion_failed: -?[0-9]+ != -?[0-9]+", diag.message):
            message = (
                "Numeric assertion failed. Trace a singleton and a full-length example. "
                "Check the initial state, update order and the state after the last update "
                "before returning a fallback."
            )
        elif diag.message.startswith("assertion_failed"):
            message = (
                "Test assertion failed. Check success versus failure, exact return values, "
                "boundary conditions and reason strings against the task contract."
            )
        else:
            message = "Test execution failed. Check unhandled failures and runtime bounds."
        if message not in messages:
            messages.append(message)
    if not messages:
        messages.append("Tests failed. Recheck the public task contract and runtime bounds.")
    messages = messages[:8]
    if public_reason_failed and "std.num.parse_u64" in prompt:
        messages.append(
            "Check both parse failures (std.Malformed and std.Overflow) against "
            "the contract. Apply value limits after parsing succeeds.",
        )
    reminder = "Keep working syntax. Use plain `let` even for reassigned locals."
    return "\n".join([*messages, reminder])


_OLD_BINDING = re.compile(r"\b(?:let\s+mut|var)\s+(\w+)")

_REPAIR_PATTERNS = (
    (
        _OLD_BINDING,
        "Use plain `let` for all locals, including new ones. Keep call-site `mut`. "
        "Remove unused locals.",
    ),
    (
        re.compile(r"\busize\b|\bas\s+[ui](?:8|16|32|64)\b"),
        "Use u64 indices directly as xs[i]. Remove Rust casts. Widen bytes with .to_u64().",
    ),
    (
        re.compile(r"\.pop\s*\(\s*\)"),
        "Check every Vec.pop() for std.NotFound, even after a length guard. "
        "Use a typed `std.NotFound {}` catch arm. Keep the signature unchanged.",
    ),
    (
        re.compile(r"\?\?\s*catch\b"),
        "Do not combine `??` with `catch`. Handle fallible calls directly in `catch { ... }`; "
        "`??` is only for `Option<T>`.",
    ),
)


def _repair_hints(path: Path, root: Path) -> list[str]:
    """Scan for repeated mistakes and show only bounded binding names and locations."""
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return []
    # Skip quoted text and line comments when looking for ported syntax.
    code = [_STRIP_STR_COMMENT_RE.sub(" ", line) for line in lines]
    hints = []
    for pattern, advice in _REPAIR_PATTERNS:
        hits = [(i, match) for i, line in enumerate(code, 1) if (match := pattern.search(line))]
        if hits:
            numbers = ", ".join(str(i) for i, _ in hits[:8]) + (", ..." if len(hits) > 8 else "")
            if pattern is _OLD_BINDING:
                names = [m[1] for _, m in hits[:8] if len(m[1]) <= 40]
                if names:
                    starts = ", ".join(f"`let {n}`" for n in names)
                    advice += f" Start declarations with {starts}."
            name = path.relative_to(root).as_posix()
            hints.append(f"- {name[-120:]} lines {numbers}: {advice}")
    return hints


def blood_compiler_feedback(
    diagnostics: tuple[Diagnostic, ...], workspace: Path, editable_files: frozenset[str]
) -> str:
    """Only attach source context for the files shown to the model."""
    root = workspace.resolve()
    editable = {(root / name).resolve() for name in editable_files}
    visible = []
    sources: list[Path] = []
    for diag in diagnostics:
        try:
            path = (root / diag.file).resolve()
            if path in editable and path.is_relative_to(root):
                visible.append(diag)
                if len(sources) < 3 and path not in sources:
                    sources.append(path)
        except (OSError, RuntimeError, ValueError):
            continue
    if not visible:
        hints: list[str] = []
        for name in sorted(editable_files):
            try:
                candidate = (root / name).resolve()
                if candidate.is_file() and candidate.is_relative_to(root):
                    hints.extend(_repair_hints(candidate, root))
                    if len(hints) >= 3:
                        break
            except (OSError, RuntimeError, ValueError):
                continue
        base_msg = (
            "Compilation failed outside the editable source or without a location. "
            "Check the original namespace, visibility, function signatures and effects."
        )
        if not hints:
            return base_msg
        return base_msg + "\nWhole-file checks before resubmitting:\n" + "\n".join(hints[:3])
    hints = [hint for path in sources for hint in _repair_hints(path, root)]
    if not hints:
        return compress_diagnostics(tuple(visible), workspace=workspace)
    prefix = "Whole-file checks before resubmitting:\n" + "\n".join(hints[:3]) + "\n"
    return prefix + compress_diagnostics(
        tuple(visible), workspace=workspace, context_radius=1, max_chars=3200 - len(prefix)
    )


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
    if "\x00" in rel_file:
        return ""
    try:
        candidate = (workspace / rel_file).resolve()
        candidate.relative_to(workspace.resolve())
        if not candidate.is_file():
            return ""
        lines = candidate.read_text(encoding="utf-8", errors="ignore").splitlines()
    except (ValueError, OSError):
        return ""
    start = max(1, line_no - radius)
    end = min(len(lines), line_no + radius)
    rendered = []
    for idx in range(start, end + 1):
        marker = ">" if idx == line_no else " "
        rendered.append(f"  {marker} {idx:4d} | {lines[idx - 1]}")
    return "\n".join(rendered)
