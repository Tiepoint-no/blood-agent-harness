"""Whole-file repair guidance stays separate from compiler evidence."""

import json
import shutil
from pathlib import Path

import pytest

from blood_agent_harness import load_pack
from blood_agent_harness.diagnostics import (
    blood_compiler_feedback,
    blood_test_feedback,
    load_diagnostics_map,
    parse_diagnostics,
)
from blood_agent_harness.models import Diagnostic
from blood_agent_harness.pack import compile_skill_tiers, extract_blood_snippets


@pytest.mark.parametrize("version", ["0.0.25", "0.0.26", "0.0.27", "0.0.28", "0.0.30"])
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
    assert "remaining capacity" in msg and "room / b" in msg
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


def test_binding_repair_shows_valid_declarations_and_preserves_input(tmp_path: Path) -> None:
    source = (
        "let mut index: u64 = 0\n"
        'let note = "let mut fake"\n'
        "call(mut index) // var skip\n"
        "if ready { let mut done = true }\n"
        "var count = index\n"
    )
    path = tmp_path / "edit.blood"
    path.write_text(source)
    diag = Diagnostic(path.name, 1, 5, "error", "old_syntax", "bad binding")
    msg = blood_compiler_feedback((diag,), tmp_path, frozenset({path.name}))
    assert all(f"`let {name}`" in msg for name in ("index", "done", "count"))
    assert "`let fake`" not in msg and "`let skip`" not in msg
    assert "1, 4, 5" in msg and "plain `let`" in msg
    assert path.read_text() == source


def test_unit_loop_hint_requires_a_loop_and_a_unit_result() -> None:
    def hint(line: str, found: str) -> str:
        raw = (
            f"[check] rejected type_mismatch: expected `u64`, found `{found}` "
            f"at edit.blood:2:5\n  2 | {line}"
        )
        return parse_diagnostics("", raw)[0].hint

    assert "after the loop" in hint("while true {", "()")
    assert ".clone()" not in hint("while true {", "()")
    assert "after the loop" not in hint("while true {", "str")
    assert "after the loop" not in hint("call()", "()")


def test_parse_repair_separates_parse_errors_from_value_checks() -> None:
    diag = Diagnostic(
        "private.blood",
        1,
        1,
        "error",
        "TEST_FAILED",
        'assertion_failed: "private_input" != "invalid"',
    )
    prompt = 'Use std.num.parse_u64 and reject invalid input with "invalid".'
    msg = blood_test_feedback((diag,), prompt)
    assert '"invalid"' in msg and "std.Overflow" in msg and "std.Malformed" in msg
    assert "private" not in msg and "remaining capacity" not in msg
    assert "std.Overflow" not in blood_test_feedback((diag,), 'Reject with "invalid".')
    assert '"invalid"' not in blood_test_feedback((diag,), "Use std.num.parse_u64.")


def test_numeric_repair_checks_final_transition_without_operands() -> None:
    diag = Diagnostic("hidden", 1, 1, "error", "TEST_FAILED", "assertion_failed: 73 != 84")
    msg = blood_test_feedback((diag,), "Process data.")
    assert "singleton" in msg and "last update" in msg
    assert "73" not in msg and "84" not in msg


@pytest.mark.parametrize(
    "variant",
    [
        "0.0.27-repair",
        "0.0.27-repair-v2",
        "0.0.27-repair-v3",
        "0.0.27-repair-v4",
        "0.0.27-repair-v5",
    ],
)
def test_compact_027_repair_variant_preserves_shipped_pack(tmp_path: Path, variant: str) -> None:
    root = Path(__file__).resolve().parents[1]
    base = root / "packs" / "blood-0.0.27"
    shipped = load_pack(base)
    assert shipped.pack_sha256 == "941e3fa3e61a058ad2b3ee69aa74864f4601733f69c7d5ef973d15f07b6e33a5"

    source = root / "pack_sources" / "variants" / variant
    cards = compile_skill_tiers(
        blood_version=shipped.blood_version,
        upstream_skill_md=(source / "upstream_skill.md").read_text(encoding="utf-8"),
        pitfalls_md=(source / "pitfalls.md").read_text(encoding="utf-8"),
        exemplars_md=(root / "pack_sources/0.0.27/exemplars.md").read_text(encoding="utf-8"),
    )
    # Reconstruct the verified variant offline using the original compiler metadata.
    shutil.copyfile(source / "verified-manifest.json", tmp_path / "manifest.json")
    for name in ("stdlib_index.json", "diagnostics_map.json"):
        origin = (
            source if name == "diagnostics_map.json" and variant.endswith(("-v4", "-v5")) else base
        )
        shutil.copyfile(origin / name, tmp_path / name)
    (tmp_path / "skills").mkdir()
    for tier, text in cards.items():
        (tmp_path / "skills" / f"{tier}.md").write_text(text, encoding="utf-8")
    pack = load_pack(tmp_path)
    assert pack.pack_sha256 != shipped.pack_sha256
    assert pack.compiler_sha256 == shipped.compiler_sha256
    assert pack.capabilities == shipped.capabilities
    assert pack.snippet_checks and all(check.passed for check in pack.snippet_checks)
    card = pack.skill_for_tier("compact")
    code = "\n".join(extract_blood_snippets(card))
    assert "Vec<u64>" in code and "let value = xs[i]\n" in code
    assert code.index("limit - total") < code.index("total += value")
    assert "last update" in card and "parse failure" in card
    original = "9f5bf2e19bcf7a2fec5b8ed79232ea2a6435024b885509dfb1e31e9a2c3c6582"
    if variant == "0.0.27-repair":
        assert pack.pack_sha256 == original
    else:
        assert pack.pack_sha256 != original
        assert "let mut" not in code
        assert "let ready: bool = false" in code
        assert code.index("ready = true") < code.index("if !ready { fail")
        upstream = (source / "upstream_skill.md").read_text(encoding="utf-8")
        assert card.rstrip().endswith(upstream.strip())
        v2 = "778ede52052af93936d7cfcafdbab9bd13041e6201631b8b87ac43dff0e46c96"
        if variant == "0.0.27-repair-v2":
            assert pack.pack_sha256 == v2
        else:
            assert pack.pack_sha256 != v2
            assert " is .Some(" in code and ".is " not in code
            assert 's.byte(i) == ":".byte(0)' in code
            assert "let mut" not in card
            assert "file=PATH" in card
    v3 = "64237719ba0a46a862cb5c4630b19bdff4a98a434f193e61587fb9d13abd6861"
    if variant.endswith("-v3"):
        assert pack.pack_sha256 == v3
    if variant.endswith(("-v4", "-v5")):
        assert pack.pack_sha256 != v3
        assert pack.skill_token_estimates["compact"] < 907  # Verified v3 compact size.
        assert "std.Malformed { .. } => 1" in code and "std.Overflow {} => fail" in code
        assert 'tag == "log"' in code and 'tag.starts_with("log.")' in code
        assert "?? catch" not in code
        assert all(term not in card for term in ("localhost", "127.0.0.1", "parse_or_default"))

    if variant.endswith("-v5"):
        assert "std.text.ascii_lower_str(" in code
        assert "let labels: Vec<str> = []" in code
        assert '"$name-$n"' in code
        assert "collect_tags" not in card and "digest_items" not in card
        assert pack.skill_token_estimates["compact"] <= 750


def test_parse_advice_is_shared_across_public_reasons() -> None:
    reasons = [f'"error{i}"' for i in range(8)]
    failures = tuple(
        Diagnostic("hidden", 1, 1, "error", "TEST_FAILED", f'assertion_failed: "x" != {r}')
        for r in reasons
    )
    msg = blood_test_feedback(failures, "Use std.num.parse_u64 with " + ", ".join(reasons))
    assert all(r in msg for r in reasons)
    assert msg.count("std.Overflow") == 1


@pytest.mark.parametrize("version", ["v4", "v5"])
def test_distinguishes_parse_arms_from_ambient_effects(tmp_path: Path, version: str) -> None:
    source = Path(__file__).resolve().parents[1] / f"pack_sources/variants/0.0.27-repair-{version}"
    rules = load_diagnostics_map(source / "diagnostics_map.json")

    def diagnose(code: str, message: str, line: str) -> str:
        (tmp_path / "effects.blood").write_text(line)
        raw = f"[check] rejected {code}: {message} (effects.blood) at effects.blood:1:5"
        return parse_diagnostics("", raw, diagnostics_map=rules, workspace=tmp_path)[0].hint

    syntax = "expected comma, newline or }"
    for line in ("std.Malformed { .. } => 1", "std.Overflow {} => fail Fault {}"):
        hint = diagnose("syntax_error", syntax, line)
        assert "catch" in hint and "??" in hint and "needs" not in hint
    missing = "this `catch` does not cover every case of `std.Malformed`"
    assert "catch" in diagnose("non_exhaustive_match", missing, "read() catch {")
    unreachable = "no failure reaches this `catch` (for a `.None`, write `?? ..` instead)"
    line = "std.num.parse_u64(text) ?? default_value catch {"
    hint = diagnose("unreachable_catch_arm", unreachable, line)
    assert "catch" in hint and "??" in hint and "leading dot" not in hint
    assert hint != diagnose("unreachable_catch_arm", unreachable, "item catch {")
    assert "std.Malformed" not in diagnose("syntax_error", syntax, "item() ?? catch {")
    assert "std.Malformed" in diagnose("syntax_error", syntax, "std.num.parse_u64(s) ?? catch {")
    assert not diagnose("syntax_error", syntax, "let x = {")
    assert "needs" in diagnose("missing_capability", "missing capability", "read()")
    assert "needs" in diagnose("missing_effect", "undeclared service", "read()")
    assert "catch" not in diagnose("syntax_error", "missing )", "throw std.Malformed { .. }")


def test_default_diagnostics_strip_effects_filename_and_handle_fallback_catch() -> None:
    raw_plain = (
        "[load] rejected syntax_error: expected `}` (effects.blood) at effects.blood:6:5\n"
        "  6 |     let x = 1 +"
    )
    (diag_plain,) = parse_diagnostics("", raw_plain)
    assert "ambient effects" not in diag_plain.hint

    raw_missing = "[check] rejected missing_effect: undeclared effect at app.blood:2:3"
    (diag_missing,) = parse_diagnostics("", raw_missing)
    assert "ambient effects" in diag_missing.hint

    raw_combo = (
        "[load] rejected syntax_error: expected `}` (effects.blood) at effects.blood:6:5\n"
        "  6 |     let x = parse(s) ?? catch { _ => 0 }"
    )
    (diag_combo,) = parse_diagnostics("", raw_combo)
    assert "Do not combine `??` with `catch`" in diag_combo.hint

    # String literals and line comments containing `?? catch` must not trigger the fallback hint
    raw_comment = (
        "[load] rejected syntax_error: expected `}` (effects.blood) at effects.blood:6:5\n"
        '  6 |     let note = "avoid ?? catch" // ?? catch'
    )
    (diag_comment,) = parse_diagnostics("", raw_comment)
    assert "Do not combine `??` with `catch`" not in diag_comment.hint


def test_compiler_feedback_scans_editable_files_when_diagnostics_only_hit_protected_files(
    tmp_path: Path,
) -> None:
    (tmp_path / "solution.blood").write_text(
        "let mut total: u64 = 0\nlet x = parse(s) ?? catch { _ => 0 }\n"
    )
    (tmp_path / "cases.blood").write_text("let secret_case = 999\n")
    external = Diagnostic("cases.blood", 3, 5, "error", "unbound_name", "solve (cases.blood)")
    msg = blood_compiler_feedback((external,), tmp_path, frozenset({"solution.blood"}))
    assert "Whole-file checks before resubmitting:" in msg
    assert "`let total`" in msg
    assert "Do not combine `??` with `catch`" in msg
    assert "secret_case" not in msg and "999" not in msg


def test_v5_targets_lowercase_vectors_and_interpolation(tmp_path: Path) -> None:
    source = Path(__file__).resolve().parents[1] / "pack_sources/variants/0.0.27-repair-v5"
    rules = load_diagnostics_map(source / "diagnostics_map.json")

    def diagnose(code: str, message: str, line: str) -> str:
        (tmp_path / "example.blood").write_text(line)
        raw = f"[check] rejected {code}: {message} (example.blood) at example.blood:1:5"
        return parse_diagnostics("", raw, diagnostics_map=rules, workspace=tmp_path)[0].hint

    method = "no method `.to_ascii_lowercase` on `str`"
    wrong_type = "expected `u8`, found `str`"
    lower = "std.text.ascii_lower_str"
    assert lower in diagnose("dot_call", method, "s.to_ascii_lowercase()")
    assert lower in diagnose("type_mismatch", wrong_type, "std.text.ascii_lower(s)")
    assert lower in diagnose("unbound_name", "std.text.to_ascii_lowercase is not bound", "")
    assert lower not in diagnose(
        "dot_call", method.replace("str", "Item"), "x.to_ascii_lowercase()"
    )
    assert lower not in diagnose("type_mismatch", wrong_type, "emit(s)")
    mixed = diagnose("type_mismatch", wrong_type, "take(s, std.text.ascii_lower(b))")
    assert not mixed or ("If the marked string" in mixed and "for byte arguments" in mixed)
    assert lower not in diagnose(
        "type_mismatch", "expected `u8`, found `u64`", "std.text.ascii_lower(n)"
    )
    vec = "a path uses dots: `Vec.new`"
    assert "[]" in diagnose("syntax_error", vec, "let a = Vec::new()")
    assert "[]" not in diagnose("trait_impl", "missing method", "Vec.new()")
    field = "missing field `items: buf<u64>` in `std.Vec`"
    assert "[]" in diagnose("missing_struct_field", field, "let x: Vec<u64> = Vec {}")
    assert "[]" not in diagnose("missing_struct_field", field.replace("std.", ""), "Vec {}")
    assert "[]" not in diagnose("syntax_error", vec.replace("Vec", "Map"), "Map::new()")
    assert "interpolat" in diagnose("invalid_operator", "found `str`; `str` has no `+`", "a + b")
    assert "interpolat" not in diagnose(
        "invalid_operator", "found `Foo`; `Foo` has no `+`", "a + b"
    )
