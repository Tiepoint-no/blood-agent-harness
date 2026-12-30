"""Whole-file repair guidance stays separate from compiler evidence."""

import json
from pathlib import Path

import pytest

from blood_agent_harness import load_pack
from blood_agent_harness.diagnostics import (
    blood_compiler_feedback,
    blood_test_feedback,
    parse_diagnostics,
)
from blood_agent_harness.models import Diagnostic
from blood_agent_harness.pack import extract_blood_snippets


@pytest.mark.parametrize("version", ["0.0.25", "0.0.26", "0.0.27", "0.0.28"])
def test_compact_demonstrates_checked_vector_operations(version: str) -> None:
    pack = load_pack(Path(__file__).resolve().parents[1] / "packs" / f"blood-{version}")
    card = pack.skill_for_tier("compact")
    code = "\n".join(extract_blood_snippets(card))
    assert ".pop() catch" in code and "std.NotFound" in code
    assert "[i]" in code and "i += 1" in code
    assert "let mut" not in code and "usize" not in code
    assert "closing fence" in card


def test_repair_finds_later_errors_even_when_parser_stops_early(tmp_path: Path) -> None:
    (tmp_path / "edit.blood").write_text(
        'let mut n = 0\nlet s = "let mut fake"\n// let mut ignored\n'
        "call(mut n)\nlet mut k: usize = 0\nvar b = xs[k as usize]\nlet v = xs.pop()\n"
    )
    (tmp_path / "checks.blood").write_text("let mut hidden = 1\n")
    first = Diagnostic("./edit.blood", 1, 5, "error", "old_syntax", "bad binding")
    hidden = Diagnostic("checks.blood", 1, 1, "error", "private", "secret")
    msg = blood_compiler_feedback((hidden, first), tmp_path, frozenset({"edit.blood"}))
    assert "1, 5, 6" in msg and "5, 6" in msg
    assert "u64" in msg and "std.NotFound" in msg
    assert "secret" not in msg and "hidden" not in msg
    assert "bad binding" in msg and "old_syntax" in msg
    assert len(msg) <= 3200


def test_repair_does_not_infer_syntax_from_text_or_call_site_mut(tmp_path: Path) -> None:
    (tmp_path / "edit.blood").write_text(
        'let s = "escaped \\" let mut and xs.pop()"\ncall(mut n)\n// var n: usize\n'
    )
    diag = Diagnostic("edit.blood", 2, 1, "error", "unused_local", "unused")
    msg = blood_compiler_feedback((diag,), tmp_path, frozenset({"edit.blood"}))
    assert "Whole-file" not in msg
    assert "unused" in msg


def test_repair_budget_includes_hints_and_preserves_first_error(tmp_path: Path) -> None:
    (tmp_path / "edit.blood").write_text("let mut x = 0\n" * 250)
    diag = Diagnostic("edit.blood", 1, 1, "error", "old_syntax", "first" + "x" * 4000)
    msg = blood_compiler_feedback((diag,), tmp_path, frozenset({"edit.blood"}))
    assert "Whole-file" in msg and "first" in msg and "[truncated]" in msg
    assert len(msg) <= 3200


def test_overflow_feedback_discloses_no_case_details() -> None:
    diag = Diagnostic("secret.blood", 1, 1, "error", "TEST_FAILED", "integer_overflow")
    msg = blood_test_feedback((diag,), "Process data.")
    assert "before" in msg and "overflow" in msg
    assert "secret" not in msg


def test_repair_distinguishes_same_filename_in_multiple_modules(tmp_path: Path) -> None:
    files = ("first/lib.blood", "second/lib.blood")
    for name in files:
        (tmp_path / name).parent.mkdir()
        (tmp_path / name).write_text("let mut x = 1\n")
    diagnostics = tuple(Diagnostic(f, 1, 5, "error", "old_syntax", "bad") for f in files)
    msg = blood_compiler_feedback(diagnostics, tmp_path, frozenset(files))
    for name in files:
        assert f"{name} lines 1" in msg


def test_compact_027_models_owned_strings_without_obsolete_bindings() -> None:
    pack = load_pack(Path(__file__).resolve().parents[1] / "packs" / "blood-0.0.27")
    card = pack.skill_for_tier("compact")
    code = "\n".join(extract_blood_snippets(card))
    assert "[i].clone()" in code
    assert "let mut" not in card
    assert "unused" in card and "closing fence" in card


@pytest.mark.parametrize(
    ("code", "error", "expected"),
    [
        ("view_escapes", "borrowed view", ".clone()"),
        ("unbound_name", "std.num.u64_to_str (edit.blood)", '"$n"'),
        ("dot_call", "no method `.slice` on `str`", "s[a..b]"),
    ],
)
def test_editable_repair_explains_blood_idioms(
    tmp_path: Path, code: str, error: str, expected: str
) -> None:
    (tmp_path / "edit.blood").write_text("return value\n")
    (diag,) = parse_diagnostics("", f"edit.blood:1:1: error[{code}]: {error}")
    msg = blood_compiler_feedback((diag,), tmp_path, frozenset({"edit.blood"}))
    assert expected in msg and error in msg
    assert expected not in blood_compiler_feedback((diag,), tmp_path, frozenset())


def test_repair_does_not_replace_a_compiler_hint_or_guess_a_custom_method(tmp_path: Path) -> None:
    (tmp_path / "edit.blood").write_text("return value\n")
    diagnostics = parse_diagnostics(
        json.dumps(
            [
                dict(
                    file="edit.blood", code="view_escapes", message="view", hint="finish borrowing"
                ),
                dict(file="edit.blood", code="dot_call", message="no method `.slice` on `Table`"),
            ]
        ),
        "",
    )
    msg = blood_compiler_feedback(diagnostics, tmp_path, frozenset({"edit.blood"}))
    assert "finish borrowing" in msg and ".clone()" not in msg and "s[a..b]" not in msg


@pytest.mark.parametrize(
    ("failure", "advice"),
    [
        ("bounds_check", "index"),
        ("assertion_failed: 312 != 409", "state"),
        ("assertion_failed", "boundary"),
    ],
)
def test_vm_repairs_preserve_working_syntax_and_hide_operands(failure: str, advice: str) -> None:
    diag = Diagnostic("hidden.blood", 1, 1, "error", "TEST_FAILED", failure)
    msg = blood_test_feedback((diag, diag), "Process data.")
    assert msg.count("plain `let`") == 1
    assert advice in msg and "hidden" not in msg
    assert "312" not in msg and "409" not in msg


def test_ownership_error_overrides_variant_guess_but_respects_pack_code() -> None:
    raw = json.dumps(
        {
            "diagnostics": [
                "[access] rejected view_escapes: borrowed view at edit.blood:1:9 (expr 5)\n"
                "  1 | first = .Some(item)\n"
                "  hint: return `-> view T from { items }` or keep an owned copy"
            ]
        }
    )
    (diag,) = parse_diagnostics("", raw)
    assert all(method in diag.hint for method in (".clone()", ".to_vec()", ".to_owned()"))
    assert "leading dot" not in diag.hint and "-> view" not in diag.hint
    rules = (
        {"pattern": "Some", "code": "enum", "hint": "use a dot"},
        {"pattern": "never", "code": "view_escapes", "hint": "own this value"},
    )
    (custom,) = parse_diagnostics("", raw, diagnostics_map=rules)
    assert custom.hint == "own this value"


def test_binding_error_is_not_an_effect_due_to_filename() -> None:
    raw = "[load] rejected old_syntax: `let mut` was removed (effects.blood) at effects.blood:2:5"
    rules = ({"pattern": "effect", "code": "needs", "hint": "add effects"},)
    (diag,) = parse_diagnostics("", raw, diagnostics_map=rules)
    assert "plain `let`" in diag.hint
