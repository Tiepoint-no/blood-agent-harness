from __future__ import annotations

import json
from pathlib import Path

import pytest

from blood_agent_harness.capabilities import (
    check_capability_ceiling,
    parse_package_blood,
)
from blood_agent_harness.diagnostics import compress_diagnostics, parse_diagnostics

SAMPLE_PKG = """\
Package {
    name: "bundle_check"
    version: "0.1.0"
    toolchain: "0.0.25"
    caps: [.Env, .Fs, .Stdio]
    entry: "bundle_check.main"
}
"""


def test_parse_package_blood_extracts_fields_and_caps() -> None:
    manifest = parse_package_blood(SAMPLE_PKG)
    assert manifest.name == "bundle_check"
    assert manifest.version == "0.1.0"
    assert manifest.toolchain == "0.0.25"
    assert manifest.caps == (".Env", ".Fs", ".Stdio")
    assert manifest.entry == "bundle_check.main"


def test_capability_guard_rejects_widening_and_toolchain_tamper() -> None:
    widened = SAMPLE_PKG.replace("[.Env, .Fs, .Stdio]", "[.Env, .Fs, .Stdio, .Net]")
    diff = check_capability_ceiling(SAMPLE_PKG, widened, allowed_caps=[".Env", ".Fs", ".Stdio"])
    assert not diff.passed
    assert diff.violated_caps == (".Net",)
    assert diff.added_caps == (".Net",)
    assert "disallowed capabilities" in diff.reason

    narrowed = SAMPLE_PKG.replace("[.Env, .Fs, .Stdio]", "[.Stdio]")
    diff_ok = check_capability_ceiling(SAMPLE_PKG, narrowed, allowed_caps=["Env", "Fs", "Stdio"])
    assert diff_ok.passed
    assert diff_ok.removed_caps == (".Env", ".Fs")

    bumped = SAMPLE_PKG.replace('"0.0.25"', '"0.0.26"')
    diff_tc = check_capability_ceiling(SAMPLE_PKG, bumped)
    assert not diff_tc.passed
    assert diff_tc.toolchain_changed is True


def test_parse_package_blood_rejects_missing_required_fields() -> None:
    with pytest.raises(ValueError, match="missing required field"):
        parse_package_blood('Package { name: "x" }')


def test_parse_package_blood_blocks_comment_and_duplicate_bypasses() -> None:
    comment_bypass = (
        'Package { name: "x" version: "0.1.0" toolchain: "0.0.25" /* caps: [] */ caps: [.Net] }'
    )
    diff = check_capability_ceiling(
        SAMPLE_PKG, comment_bypass, allowed_caps=[".Env", ".Fs", ".Stdio"]
    )
    assert not diff.passed
    assert diff.violated_caps == (".Net",)

    tc_bypass = (
        'Package { name: "x" version: "0.1.0" toolchain: "0.0.26" '
        '/* toolchain: "0.0.25" */ caps: [] }'
    )
    diff_tc = check_capability_ceiling(
        SAMPLE_PKG, tc_bypass, allowed_caps=[".Env", ".Fs", ".Stdio"]
    )
    assert not diff_tc.passed
    assert diff_tc.toolchain_changed is True

    bracket_comment = (
        'Package { name: "x" version: "0.1.0" toolchain: "0.0.25" caps: [ /* ] */ .Net ] }'
    )
    diff_br = check_capability_ceiling(SAMPLE_PKG, bracket_comment, allowed_caps=[])
    assert not diff_br.passed
    assert diff_br.violated_caps == (".Net",)

    dup_caps = 'Package { name: "x" version: "0.1.0" toolchain: "0.0.25" caps: [] caps: [.Net] }'
    with pytest.raises(ValueError, match="duplicate caps"):
        parse_package_blood(dup_caps)


def test_parse_diagnostics_handles_json_and_text_with_hints(tmp_path: Path) -> None:
    src = tmp_path / "demo.blood"
    src.write_text(
        "namespace demo\nfn bad(x: &mut Vec<str>) {\n    let y = Some(x)\n}\n",
        encoding="utf-8",
    )

    json_payload = json.dumps(
        {
            "diagnostics": [
                {
                    "file": "demo.blood",
                    "line": 2,
                    "column": 11,
                    "severity": "error",
                    "code": "E101",
                    "message": "unexpected token `&mut`",
                }
            ]
        }
    )
    diags_json = parse_diagnostics(json_payload, "", workspace=tmp_path)
    assert len(diags_json) == 1
    assert diags_json[0].code == "E101"
    assert "call-site `mut name`" in diags_json[0].hint

    # Non-diagnostic JSON on stdout falls through to stderr text diagnostics
    fallback = parse_diagnostics(
        '{"status": "failed"}',
        "demo.blood:3:13: error[E202]: unresolved `Some`\n",
        workspace=tmp_path,
    )
    assert len(fallback) == 1
    assert fallback[0].code == "E202"

    # Explicit null span and non-numeric line do not crash
    null_span = json.dumps(
        {"diagnostics": [{"file": "demo.blood", "span": None, "line": "?", "message": "oops"}]}
    )
    diags_null = parse_diagnostics(null_span, "", workspace=tmp_path)
    assert len(diags_null) == 1 and diags_null[0].line == 0

    text_stderr = "demo.blood:3:13: error[E202]: unresolved identifier `Some`\n"
    diags_text = parse_diagnostics("", text_stderr, workspace=tmp_path)
    assert len(diags_text) == 1
    assert diags_text[0].line == 3
    assert "leading dot" in diags_text[0].hint

    compressed = compress_diagnostics(diags_text, workspace=tmp_path, context_radius=1)
    assert "demo.blood:3:13" in compressed
    assert ">    3 |     let y = Some(x)" in compressed


def test_diagnostics_strip_telemetry_dedup_lint_and_detect_infra_errors() -> None:
    from blood_agent_harness.diagnostics import is_infrastructure_failure

    noisy = json.dumps(
        {
            "work": {"ms": 12},
            "causes": ["a"],
            "answers": [1, 2],
            "head": "abc",
            "roots": ["."],
            "diagnostics": [
                {
                    "file": "a.blood",
                    "line": 4,
                    "col": 5,
                    "code": "L001",
                    "message": "\x1b[31munexpected `let mut` binding\x1b[0m",
                },
                {
                    "file": "a.blood",
                    "line": 4,
                    "col": 5,
                    "code": "L001",
                    "message": "unexpected `let mut` binding",
                },
            ],
        }
    )
    parsed = parse_diagnostics(noisy, "")
    assert len(parsed) == 1
    assert parsed[0].message == "unexpected `let mut` binding"
    assert "mutable by default" in parsed[0].hint

    vm_hint = parse_diagnostics("", "a.blood:9:1: error: std.tape requires vm engine\n")
    assert "--engine vm" in vm_hint[0].hint

    assert is_infrastructure_failure(127, "", "executable not found: blood") is True
    assert is_infrastructure_failure(1, "", "error: could not start clang") is True
    assert (
        is_infrastructure_failure(1, "", "blood: toolchain 0.0.26 is not installed")
        is True
    )
    assert (
        is_infrastructure_failure(
            1, "", "run `blood toolchain install 0.0.26` (or set BLOOD_TOOLCHAIN=local)"
        )
        is True
    )
    assert (
        is_infrastructure_failure(
            2,
            "",
            (
                "blood: ./package.blood pins Blood 0.0.26, "
                "which is older than the minimum allowed checkout pin 0.0.30"
            ),
        )
        is True
    )
    assert is_infrastructure_failure(1, "", "a.blood:2:1: error: unknown field toolchain") is False
    assert is_infrastructure_failure(1, "", "a.blood:2:1: error: type mismatch") is False


def test_parse_diagnostics_blood_026_query_v2_lint_and_vm_test(tmp_path: Path) -> None:
    (tmp_path / "probe.blood").write_text(
        "namespace probe\n/* bad comment */\npub fn f(x: str) -> u64 { std.str.len(x) }\n",
        encoding="utf-8",
    )

    # 1. Blood 0.0.26 query-v2 `blood --all-errors --frozen --json check` (diagnostics: list[str])
    query_v2_payload = json.dumps(
        {
            "route": "query-v2",
            "stage": "load",
            "ok": False,
            "work": {"decoded_units": 0},
            "diagnostics": [
                "[load] rejected syntax_error: Blood has no `/*` block comments; "
                "write each line as a `//` comment (probe.blood) at probe.blood:2:1\n"
                " --> probe.blood:2:1\n  |\n2 | /* bad comment */",
                "[load] rejected unbound_name: std.str.len is not bound; did you mean "
                "std.slice.len or std.text.len? (probe.blood) at probe.blood:3:27\n"
                " --> probe.blood:3:27\n  |\n3 | pub fn f(x: str) -> u64 { std.str.len(x) }",
                "[check] rejected type_mismatch: expected `u64`, found `str` "
                "(probe.f) at probe.blood:3:27 (expr 0)\n"
                " --> probe.blood:3:27\n  |\n3 | pub fn f(x: str) -> u64 { x }",
            ],
        }
    )
    diags = parse_diagnostics(query_v2_payload, "", workspace=tmp_path)
    assert len(diags) == 3
    assert diags[0].file == "probe.blood"
    assert diags[0].line == 2
    assert diags[0].column == 1
    assert diags[0].code == "syntax_error"
    assert "no `/* ... */` block comments" in diags[0].hint
    assert diags[1].code == "unbound_name"
    assert diags[1].line == 3
    assert diags[1].column == 27
    assert "no `std.str` module" in diags[1].hint
    assert diags[2].code == "type_mismatch"
    assert "expected `u64`, found `str`" in diags[2].message

    # 2. Blood 0.0.26 `blood --frozen --json lint` (schema_version: 1, findings[].span + suggestion)
    lint_payload = json.dumps(
        {
            "schema_version": 1,
            "count": 1,
            "findings": [
                {
                    "rule": "unused_local",
                    "severity": "warning",
                    "span": {
                        "file": "probe.blood",
                        "line": 3,
                        "col": 21,
                        "snippet": "let unused: u64 = 1; 2 ",
                    },
                    "message": "local binding `unused` is never read",
                    "suggestion": "remove the binding or prefix it with `_` (`_unused`)",
                }
            ],
        }
    )
    lint_diags = parse_diagnostics(lint_payload, "", workspace=tmp_path)
    assert len(lint_diags) == 1
    assert lint_diags[0].file == "probe.blood"
    assert lint_diags[0].line == 3
    assert lint_diags[0].column == 21
    assert lint_diags[0].code == "unused_local"
    assert "prefix it with `_`" in lint_diags[0].hint

    # 3. Blood 0.0.26 `blood --frozen test --engine vm` multi-line failure output
    vm_stderr = (
        "query-v2 test scope=workspace\n"
        "probe.t1 (depth 0, Direct) vm\n"
        "  fail cases=1: assertion_failed: 1 != 2\n"
        "  rerun: blood test probe.t1 --engine vm\n"
        "probe.t2 (depth 0, Direct) vm\n"
        "  fail cases=1: assertion_failed: 1 != 3\n"
        "listed=0 picked=2 executed=2 passed=0 failed=2 skipped=0 refused=0\n"
    )
    test_diags = parse_diagnostics("", vm_stderr, workspace=tmp_path)
    assert len(test_diags) == 2
    assert test_diags[0].file == "probe.t1"
    assert test_diags[0].code == "TEST_FAILED"
    assert "assertion_failed: 1 != 2" in test_diags[0].message
    assert test_diags[1].file == "probe.t2"
    assert "assertion_failed: 1 != 3" in test_diags[1].message

    # 4. Edge cases: arrow-only loc, duplicate dedup, custom empty diagnostics_map, refused test
    arrow_dup = json.dumps(
        {
            "diagnostics": [
                "[check] rejected bad_op: bad op\n --> probe.blood:2:4\n  |\n2 | /* x */",
                "[check] rejected bad_op: bad op\n --> probe.blood:2:4\n  |\n2 | /* x */",
            ]
        }
    )
    arrow_diags = parse_diagnostics(arrow_dup, "", workspace=tmp_path, diagnostics_map=())
    assert len(arrow_diags) == 1
    assert arrow_diags[0].file == "probe.blood"
    assert arrow_diags[0].line == 2
    assert arrow_diags[0].column == 4
    assert arrow_diags[0].hint == ""

    refused_stderr = (
        "query-v2 test scope=workspace\n"
        "probe.t1 (depth 0, Direct) vm\n"
        "  refused: capability denied\n"
        "listed=0 picked=1 executed=1 passed=0 failed=0 skipped=0 refused=1\n"
        "  fail: stray trailing note\n"
    )
    refused_diags = parse_diagnostics("", refused_stderr, workspace=tmp_path)
    assert len(refused_diags) == 2
    assert refused_diags[0].file == "probe.t1"
    assert refused_diags[1].file == "<test>"

    fallback_stderr = "query-v2 test scope=workspace\n" + "\n".join(
        f"line_{i}: " + ("x" * 120) for i in range(10)
    )
    fb_diags = parse_diagnostics("", fallback_stderr)
    assert len(fb_diags) == 1
    assert "query-v2 test" not in fb_diags[0].message
    assert len(fb_diags[0].message) <= 600


def test_plain_query_v2_check_preserves_location_and_repair_hint() -> None:
    diag, = parse_diagnostics(
        "",
        "query-v2 check scope=workspace\n"
        "[load] rejected old_syntax: `let mut` was removed at solver.blood:8:9\n"
        "  --> solver.blood:8:9\n  |\n8 | let mut n = 0\n"
        "root cause: 1 file failed to parse\n",
    )
    assert (diag.file, diag.line, diag.column) == ("solver.blood", 8, 9)
    assert diag.code == "old_syntax"
    assert "mutable by default" in diag.hint
    assert "query-v2" not in diag.message


def test_plain_ownership_failure_keeps_the_compiler_remedy() -> None:
    diag, = parse_diagnostics(
        "",
        "[lower] unsupported ownership: keep a copy instead (`.clone()`) "
        "at solver.blood:8:5 (expr 5)\n  --> solver.blood:8:5\n  |\n8 | for p in paths {",
    )
    assert (diag.file, diag.line, diag.column) == ("solver.blood", 8, 5)
    assert ".clone()" in diag.message
    assert "for p in paths" not in diag.message
