"""Whole-file repair guidance stays separate from compiler evidence."""
from pathlib import Path

import pytest

from blood_agent_harness import load_pack
from blood_agent_harness.diagnostics import blood_compiler_feedback, blood_test_feedback
from blood_agent_harness.models import Diagnostic
from blood_agent_harness.pack import extract_blood_snippets


@pytest.mark.parametrize("version", ["0.0.25", "0.0.26", "0.0.27"])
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
