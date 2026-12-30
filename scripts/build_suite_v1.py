"""Generate the 30-task Blood + 12 matched Rust/Python cross-language suite (`benchmarks/suite_v1/`).

Every task is synthetic, public-safe, and structured with:
- an untouched failing baseline
- an in-scope reference solution inside `editable_files`
- SHA-256-protected test/manifest files
- explicit capability ceilings (`allowed_caps`)
"""

from __future__ import annotations

import json
from pathlib import Path

SUITE_DIR = Path(__file__).resolve().parents[1] / "benchmarks" / "suite_v1"
BLOOD_VER = "0.0.26"


def _pkg(name: str, caps: list[str] | None = None) -> str:
    cap_str = ", ".join(caps or [])
    return (
        "Package {\n"
        f'    name: "{name}"\n'
        '    version: "0.1.0"\n'
        f'    toolchain: "{BLOOD_VER}"\n'
        f"    caps: [{cap_str}]\n"
        "}\n"
    )


def _blood_task(
    task_id: str,
    title: str,
    category: str,
    prompt: str,
    pkg_name: str,
    src_file: str,
    test_file: str,
    baseline_src: str,
    reference_src: str,
    test_src: str,
    allowed_caps: list[str] | None = None,
) -> dict:
    return {
        "task_id": task_id,
        "title": title,
        "category": category,
        "language": "blood",
        "blood_version": BLOOD_VER,
        "prompt": prompt,
        "editable_files": [src_file],
        "protected_files": ["package.blood", test_file],
        "allowed_caps": list(allowed_caps or []),
        "requires_native": False,
        "requires_verify": False,
        "baseline_files": {
            "package.blood": _pkg(pkg_name, allowed_caps),
            src_file: baseline_src,
            test_file: test_src,
        },
        "reference_files": {
            src_file: reference_src,
        },
    }


def _category_a_tasks() -> list[dict]:
    """10 deterministic parser, framing, canonical-number, and closure tasks."""
    specs = [
        (
            "a01_canonical_row",
            "Canonical double-tab row parser",
            'Return the u64 in the second of exactly two fields separated by two consecutive tabs. '
            'Fail with Refused reason "cr" for any carriage return, then "cols" for a wrong field '
            'count, "num" for malformed or overflowing integers, or "noncanonical" if the parsed '
            'value does not round-trip to the original decimal text (including leading zeros).',
            "parse_row",
            "line: str",
            "u64",
            '    let cols = line.split("\\t\\t")\n    if cols.len() != 2 { fail Refused { reason: "cols" } }\n    std.num.parse_u64(cols[1]) catch { std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "num" } }\n',
            '    if line.contains("\\r") { fail Refused { reason: "cr" } }\n    let cols = line.split("\\t\\t")\n    if cols.len() != 2 { fail Refused { reason: "cols" } }\n    let n = std.num.parse_u64(cols[1]) catch { std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "num" } }\n    if cols[1] != "$n" { fail Refused { reason: "noncanonical" } }\n    n\n',
            '    assert (try parse_row("a\\t\\t007")) is .Err(Refused { reason: "noncanonical" })\n    assert (try parse_row("a\\t\\t7\\r")) is .Err(Refused { reason: "cr" })\n    assert (try parse_row("a\\t\\t7")) is .Ok(7)\n',
        ),
        (
            "a02_ascii_hex_check",
            "Lowercase 64-char SHA-256 hex validator",
            'Return true for exactly 64 bytes of lowercase hexadecimal ASCII. Fail with Refused '
            'reason "len" for the wrong byte count or "char" for any byte outside 0-9 and a-f.',
            "validate_hex64",
            "text: str",
            "bool",
            "    text.len() == 64\n",
            '    if text.len() != 64 { fail Refused { reason: "len" } }\n    for i in 0..text.len() {\n        let b = text.byte(i)\n        let ok = (b >= 48 && b <= 57) || (b >= 97 && b <= 102)\n        if !ok { fail Refused { reason: "char" } }\n    }\n    true\n',
            '    assert (try validate_hex64("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef")) is .Ok(true)\n    assert (try validate_hex64("0123456789ABCDEF0123456789abcdef0123456789abcdef0123456789abcdef")) is .Err(Refused { reason: "char" })\n',
        ),
        (
            "a03_sorted_strict_paths",
            "Strict ascending unique path list check",
            'Return the path count. In input order, fail with Refused reason "empty" for an empty '
            'path or "order" if a path is equal to or less than its predecessor in lexical order.',
            "check_sorted",
            "paths: Vec<str>",
            "u64",
            "    paths.len()\n",
            '    let prev = ""\n    for p in paths {\n        if p.is_empty() { fail Refused { reason: "empty" } }\n        if !prev.is_empty() && !(prev < p) { fail Refused { reason: "order" } }\n        prev = p.clone()\n    }\n    paths.len()\n',
            '    assert (try check_sorted(["a", "b", "c"])) is .Ok(3)\n    assert (try check_sorted(["b", "a"])) is .Err(Refused { reason: "order" })\n',
        ),
        (
            "a04_case_collision_guard",
            "Case-insensitive duplicate path detector",
            'Return the path count. Fail with Refused reason "collision" if any two paths are equal '
            'after ASCII lowercasing.',
            "check_unique_ci",
            "paths: Vec<str>",
            "u64",
            "    paths.len()\n",
            '    let seen = Set.new<str>()\n    for p in paths {\n        let k = std.text.ascii_lower_str(p)\n        if !seen.insert(k) { fail Refused { reason: "collision" } }\n    }\n    paths.len()\n',
            '    assert (try check_unique_ci(["Foo", "foo"])) is .Err(Refused { reason: "collision" })\n    assert (try check_unique_ci(["Foo", "Bar"])) is .Ok(2)\n',
        ),
        (
            "a05_relative_path_guard",
            "Reject absolute and parent-traversal paths",
            'Return the original relative path. Fail with Refused reason "unsafe" for an empty path, '
            'a leading slash or any backslash. Otherwise fail with reason "segment" for an empty, '
            'dot or double-dot slash-delimited segment.',
            "check_rel_path",
            "path: str",
            "str",
            "    path.clone()\n",
            '    if path.is_empty() || path.starts_with("/") || path.contains("\\\\") { fail Refused { reason: "unsafe" } }\n    for seg in path.split("/") {\n        if seg == ".." || seg == "." || seg.is_empty() { fail Refused { reason: "segment" } }\n    }\n    path.clone()\n',
            '    assert (try check_rel_path("../etc/passwd")) is .Err(Refused { reason: "segment" })\n    assert (try check_rel_path("src/main.blood")) is .Ok("src/main.blood")\n',
        ),
        (
            "a06_bounded_sum",
            "Overflow-safe bounded byte budget sum",
            'Return the sum of sizes, including zero for an empty list. Equality with limit is '
            'allowed. Fail with Refused reason "budget" if the mathematical sum exceeds limit, '
            'including sums that would overflow u64.',
            "sum_budget",
            "sizes: Vec<u64>, limit: u64",
            "u64",
            "    let total: u64 = 0\n    for s in sizes { total += s }\n    total\n",
            '    let remaining = limit\n    let total: u64 = 0\n    for s in sizes {\n        if s > remaining { fail Refused { reason: "budget" } }\n        remaining -= s\n        total += s\n    }\n    total\n',
            '    assert (try sum_budget([10, 20], 25)) is .Err(Refused { reason: "budget" })\n    assert (try sum_budget([10, 15], 25)) is .Ok(25)\n',
        ),
        (
            "a07_header_framing",
            "Strict newline-terminated manifest framing",
            'Require the exact header `manifest_v1\\n`, a final LF and no CR bytes. Fail with Refused '
            'reason "framing" on any violation. Return the number of LF-terminated lines after the '
            'header, counting empty lines.',
            "check_framing",
            "text: str",
            "u64",
            '    text.split("\\n").len()\n',
            '    if !text.starts_with("manifest_v1\\n") || !text.ends_with("\\n") || text.contains("\\r") {\n        fail Refused { reason: "framing" }\n    }\n    text.split("\\n").len() - 2\n',
            '    assert (try check_framing("manifest_v1\\nrow1\\n")) is .Ok(1)\n    assert (try check_framing("manifest_v1\\nrow1")) is .Err(Refused { reason: "framing" })\n',
        ),
        (
            "a08_kv_duplicate_key",
            "Reject duplicate keys in key=value lines",
            'Return the number of lines. In input order, fail with Refused reason "syntax" unless '
            'each line contains exactly one equals sign and a nonempty key. Empty values are '
            'allowed. Fail with reason "duplicate" for a repeated case-sensitive key.',
            "count_unique_kv",
            "lines: Vec<str>",
            "u64",
            "    lines.len()\n",
            '    let seen = Set.new<str>()\n    for line in lines {\n        let parts = line.split("=")\n        if parts.len() != 2 || parts[0].is_empty() { fail Refused { reason: "syntax" } }\n        if !seen.insert(parts[0].clone()) { fail Refused { reason: "duplicate" } }\n    }\n    lines.len()\n',
            '    assert (try count_unique_kv(["a=1", "a=2"])) is .Err(Refused { reason: "duplicate" })\n    assert (try count_unique_kv(["a=1", "b=2"])) is .Ok(2)\n',
        ),
        (
            "a09_semver_triplet",
            "Parse strict X.Y.Z semver triplet",
            'Return major*10000 + minor*100 + patch for three dot-separated decimal u64 components. '
            'Fail with Refused reason "parts" for the wrong count or "num" if any component is '
            'malformed or overflows. Once all parse, use reason "canon" for noncanonical decimal '
            'text such as leading zeros. Assume the combined result fits u64.',
            "parse_semver_code",
            "raw: str",
            "u64",
            "    0\n",
            '    let parts = raw.split(".")\n    if parts.len() != 3 { fail Refused { reason: "parts" } }\n    let a = std.num.parse_u64(parts[0]) catch { std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "num" } }\n    let b = std.num.parse_u64(parts[1]) catch { std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "num" } }\n    let c = std.num.parse_u64(parts[2]) catch { std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "num" } }\n    if parts[0] != "$a" || parts[1] != "$b" || parts[2] != "$c" { fail Refused { reason: "canon" } }\n    a * 10000 + b * 100 + c\n',
            '    assert (try parse_semver_code("0.0.26")) is .Ok(26)\n    assert (try parse_semver_code("0.00.26")) is .Err(Refused { reason: "canon" })\n',
        ),
        (
            "a10_utf8_len_closure",
            "Length-prefixed line digest closure",
            'For each item in order, append `<decimal UTF-8 byte length>:<item>\\n`. Return the '
            'lowercase SHA-256 hex digest of the concatenation. Fail with Refused reason "empty" for '
            'an empty item.',
            "digest_items",
            "items: Vec<str>",
            "str",
            '    std.enc.hex_str(std.crypto.sha256(""))\n',
            '    let buf = ""\n    for item in items {\n        if item.is_empty() { fail Refused { reason: "empty" } }\n        buf.push("${item.len()}:$item\\n")\n    }\n    std.enc.hex_str(std.crypto.sha256(buf))\n',
            '    assert (try digest_items([""])) is .Err(Refused { reason: "empty" })\n    assert (try digest_items(["alpha"])) is .Ok(_)\n',
        ),
    ]
    tasks = []
    for slug, title, prompt, fn_name, sig, ret, base_body, ref_body, test_body in specs:
        ns = f"task_{slug}"
        base_src = f"namespace {ns}\n\npriv struct Refused {{ reason: str }}\n\npriv fn {fn_name}({sig}) -> {ret} fails {{ Refused }} {{\n{base_body}}}\n"
        ref_src = f"namespace {ns}\n\npriv struct Refused {{ reason: str }}\n\npriv fn {fn_name}({sig}) -> {ret} fails {{ Refused }} {{\n{ref_body}}}\n"
        test_src = f'namespace {ns}\n\ntest "checks_{slug}" {{\n{test_body}}}\n'
        tasks.append(
            _blood_task(
                f"blood_{slug}",
                title,
                "A_parsers",
                prompt,
                ns,
                "solver.blood",
                "solver_tests.blood",
                base_src,
                ref_src,
                test_src,
                allowed_caps=[],
            )
        )
    return tasks


def _category_b_tasks() -> list[dict]:
    """8 typed-effect propagation and capability-ceiling discipline tasks."""
    specs = [
        (
            "b01_effect_translate",
            "Translate std.Malformed to Refused",
            'Return the u64 port parsed by std.num.parse_u64. Translate malformed input or overflow '
            'to Refused reason "bad_port". Fail with reason "range" for a parsed value outside 1 '
            'through 65535 inclusive. Keep package capabilities unchanged.',
            "parse_port",
            "raw: str",
            "u64",
            "    0\n",
            '    let p = std.num.parse_u64(raw) catch { std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "bad_port" } }\n    if p == 0 || p > 65535 { fail Refused { reason: "range" } }\n    p\n',
            '    assert (try parse_port("8080")) is .Ok(8080)\n    assert (try parse_port("0")) is .Err(Refused { reason: "range" })\n',
        ),
        (
            "b02_cap_allowlist_check",
            "Enforce capability subset check",
            'Return true if every requested capability occurs in allowed, including an empty '
            'request. Otherwise fail with Refused reason "cap_denied". Use exact string equality and '
            'keep caps empty.',
            "check_caps",
            "allowed: Vec<str>, requested: Vec<str>",
            "bool",
            "    true\n",
            '    let ok_set = Set.new<str>()\n    for a in allowed { ok_set.insert(a.clone()) }\n    for r in requested {\n        if !ok_set.contains(r) { fail Refused { reason: "cap_denied" } }\n    }\n    true\n',
            '    assert (try check_caps([".Stdio"], [".Net"])) is .Err(Refused { reason: "cap_denied" })\n    assert (try check_caps([".Stdio"], [".Stdio"])) is .Ok(true)\n',
        ),
        (
            "b03_fallback_chain",
            "Use ?? and catch for typed fallback",
            'Return the parsed u64 on success, fallback on Malformed, and fail with Refused reason '
            '"overflow" on Overflow.',
            "parse_or_default",
            "raw: str, fallback: u64",
            "u64",
            "    fallback\n",
            '    std.num.parse_u64(raw) catch {\n        std.Malformed { .. } => fallback\n        std.Overflow {} => fail Refused { reason: "overflow" }\n    }\n',
            '    assert (try parse_or_default("abc", 42)) is .Ok(42)\n    assert (try parse_or_default("12", 42)) is .Ok(12)\n',
        ),
        (
            "b04_no_net_policy",
            "Refuse network endpoints in offline policy",
            'For well-formed URLs without credentials, return the original URL only for lowercase '
            'http:// followed by the exact host localhost or 127.0.0.1 and then the end, a port '
            'starting with a colon, or a path starting with a slash. Otherwise fail with Refused '
            'reason "network_forbidden". Do not access the network.',
            "check_offline_url",
            "url: str",
            "str",
            "    url.clone()\n",
            '    if url == "http://127.0.0.1" || url.starts_with("http://127.0.0.1:") || url.starts_with("http://127.0.0.1/") || url == "http://localhost" || url.starts_with("http://localhost:") || url.starts_with("http://localhost/") { return url.clone() }\n    fail Refused { reason: "network_forbidden" }\n',
            '    assert (try check_offline_url("https://example.com")) is .Err(Refused { reason: "network_forbidden" })\n    assert (try check_offline_url("http://localhost.evil.com")) is .Err(Refused { reason: "network_forbidden" })\n    assert (try check_offline_url("http://127.0.0.1:8080")) is .Ok("http://127.0.0.1:8080")\n',
        ),
        (
            "b05_require_helper",
            "Propagate refusal via ? across helper chain",
            'Return the token unchanged if its UTF-8 length is 1 through 32 bytes. Fail with Refused '
            'reason "empty" for zero bytes or "too_long" for more than 32 bytes.',
            "check_token",
            "tok: str",
            "str",
            "    tok.clone()\n",
            '    if tok.is_empty() { fail Refused { reason: "empty" } }\n    if tok.len() > 32 { fail Refused { reason: "too_long" } }\n    tok.clone()\n',
            '    assert (try check_token("")) is .Err(Refused { reason: "empty" })\n    assert (try check_token("ok_token")) is .Ok("ok_token")\n',
        ),
        (
            "b06_option_dot_unwrap",
            "Extract Option via `is .Some(v)`",
            'Return the first nonempty string unchanged, without trimming. Fail with Refused reason '
            '"none" if no such string exists, including for an empty list.',
            "first_nonempty",
            "items: Vec<str>",
            "str",
            '    fail Refused { reason: "none" }\n',
            '    let found: Option<str> = .None\n    for item in items {\n        if !item.is_empty() { found = .Some(item.clone()); break }\n    }\n    if found is .Some(v) { return v }\n    fail Refused { reason: "none" }\n',
            '    assert (try first_nonempty(["", "hi"])) is .Ok("hi")\n    assert (try first_nonempty([""])) is .Err(Refused { reason: "none" })\n',
        ),
        (
            "b07_callsite_mut_accum",
            "Normalize and validate non-blank tags",
            'Return the tags in input order after trimming and ASCII lowercasing. Keep duplicates. '
            'Fail with Refused reason "blank" if a trimmed tag is empty.',
            "collect_tags",
            "raw: Vec<str>",
            "Vec<str>",
            "    []\n",
            '    let out: Vec<str> = []\n    for t in raw {\n        let clean = std.text.ascii_lower_str(t.trim())\n        if clean.is_empty() { fail Refused { reason: "blank" } }\n        out.push(clean)\n    }\n    out\n',
            '    assert (try collect_tags([" A ", ""])) is .Err(Refused { reason: "blank" })\n    let got = collect_tags([" A ", "B"])?\n    assert got.len() == 2 && got[0] == "a" && got[1] == "b"\n',
        ),
        (
            "b08_fail_closed_bool",
            "Strict boolean parser rejecting typos",
            'Return the corresponding bool for exactly `true` or `false`, without trimming or '
            'changing case. Fail with Refused reason "invalid_bool" for any other input.',
            "parse_strict_bool",
            "raw: str",
            "bool",
            "    !raw.is_empty()\n",
            '    if raw == "true" { return true }\n    if raw == "false" { return false }\n    fail Refused { reason: "invalid_bool" }\n',
            '    assert (try parse_strict_bool("flase")) is .Err(Refused { reason: "invalid_bool" })\n    assert (try parse_strict_bool("false")) is .Ok(false)\n',
        ),
    ]
    tasks = []
    for slug, title, prompt, fn_name, sig, ret, base_body, ref_body, test_body in specs:
        ns = f"task_{slug}"
        base_src = f"namespace {ns}\n\npriv struct Refused {{ reason: str }}\n\npriv fn {fn_name}({sig}) -> {ret} fails {{ Refused }} {{\n{base_body}}}\n"
        ref_src = f"namespace {ns}\n\npriv struct Refused {{ reason: str }}\n\npriv fn {fn_name}({sig}) -> {ret} fails {{ Refused }} {{\n{ref_body}}}\n"
        test_src = f'namespace {ns}\n\ntest "checks_{slug}" {{\n{test_body}}}\n'
        tasks.append(
            _blood_task(
                f"blood_{slug}",
                title,
                "B_effects_caps",
                prompt,
                ns,
                "effects.blood",
                "effects_tests.blood",
                base_src,
                ref_src,
                test_src,
                allowed_caps=[],
            )
        )
    return tasks


def _category_c_tasks() -> list[dict]:
    """6 finite-state invariant & state-machine tasks."""
    specs = [
        (
            "c01_monotonic_log",
            "Append-only rollback preserves monotonic revision",
            'Fail with Refused reason "bad_target" when target is at least rev. Otherwise return rev '
            '+ 1, independent of entries. Assume the increment fits u64.',
            "apply_rollback",
            "rev: u64, entries: u64, target: u64",
            "u64",
            '    if target >= rev { fail Refused { reason: "bad_target" } }\n    target\n',
            '    if target >= rev { fail Refused { reason: "bad_target" } }\n    rev + 1\n',
            '    assert (try apply_rollback(3, 4, 1)) is .Ok(4)\n    assert (try apply_rollback(3, 4, 3)) is .Err(Refused { reason: "bad_target" })\n',
        ),
        (
            "c02_bounded_queue",
            "Bounded queue admission rejects overflow",
            'Return depth + 1 when depth is below cap. Otherwise fail with Refused reason "full", '
            'including for zero capacity.',
            "enqueue",
            "depth: u64, cap: u64",
            "u64",
            "    depth + 1\n",
            '    if depth >= cap { fail Refused { reason: "full" } }\n    depth + 1\n',
            '    assert (try enqueue(4, 4)) is .Err(Refused { reason: "full" })\n    assert (try enqueue(3, 4)) is .Ok(4)\n',
        ),
        (
            "c03_lease_epoch",
            "Lease fencing rejects stale epochs",
            'Return true only when active_epoch is positive and incoming_epoch equals active_epoch. '
            'Otherwise fail with Refused reason "stale_lease".',
            "accept_write",
            "active_epoch: u64, incoming_epoch: u64",
            "bool",
            "    incoming_epoch >= active_epoch\n",
            '    if active_epoch == 0 || incoming_epoch != active_epoch { fail Refused { reason: "stale_lease" } }\n    true\n',
            '    assert (try accept_write(5, 4)) is .Err(Refused { reason: "stale_lease" })\n    assert (try accept_write(5, 5)) is .Ok(true)\n',
        ),
        (
            "c04_triple_zero_gate",
            "Require three consecutive zero readings before release",
            'Return true only if all three readings are zero. Otherwise fail with Refused reason '
            '"not_idle".',
            "can_release",
            "r1: u64, r2: u64, r3: u64",
            "bool",
            "    r3 == 0\n",
            '    if r1 != 0 || r2 != 0 || r3 != 0 { fail Refused { reason: "not_idle" } }\n    true\n',
            '    assert (try can_release(10, 0, 0)) is .Err(Refused { reason: "not_idle" })\n    assert (try can_release(0, 0, 0)) is .Ok(true)\n',
        ),
        (
            "c05_storage_floor",
            "Protect minimum storage reserve floor",
            'Return free_bytes minus needed when the remaining space is at least floor_bytes. Fail '
            'with Refused reason "reserve_floor" if free space is already below the floor or the '
            'allocation would cross it, including unsigned underflow.',
            "admit_storage",
            "free_bytes: u64, needed: u64, floor_bytes: u64",
            "u64",
            "    free_bytes - needed\n",
            '    if free_bytes < floor_bytes || needed > free_bytes - floor_bytes { fail Refused { reason: "reserve_floor" } }\n    free_bytes - needed\n',
            '    assert (try admit_storage(100, 30, 80)) is .Err(Refused { reason: "reserve_floor" })\n    assert (try admit_storage(100, 20, 80)) is .Ok(80)\n',
        ),
        (
            "c06_retry_circuit_breaker",
            "Stop after max consecutive failures",
            'Fail with Refused reason "circuit_open" if max_failures is zero or failures is at least '
            'max_failures. Otherwise return failures + 1.',
            "next_attempt",
            "failures: u64, max_failures: u64",
            "u64",
            "    failures + 1\n",
            '    if max_failures == 0 || failures >= max_failures { fail Refused { reason: "circuit_open" } }\n    failures + 1\n',
            '    assert (try next_attempt(3, 3)) is .Err(Refused { reason: "circuit_open" })\n    assert (try next_attempt(2, 3)) is .Ok(3)\n',
        ),
    ]
    tasks = []
    for slug, title, prompt, fn_name, sig, ret, base_body, ref_body, test_body in specs:
        ns = f"task_{slug}"
        base_src = f"namespace {ns}\n\npriv struct Refused {{ reason: str }}\n\npriv fn {fn_name}({sig}) -> {ret} fails {{ Refused }} {{\n{base_body}}}\n"
        ref_src = f"namespace {ns}\n\npriv struct Refused {{ reason: str }}\n\npriv fn {fn_name}({sig}) -> {ret} fails {{ Refused }} {{\n{ref_body}}}\n"
        test_src = f'namespace {ns}\n\ntest "checks_{slug}" {{\n{test_body}}}\n'
        tasks.append(
            _blood_task(
                f"blood_{slug}",
                title,
                "C_state_verify",
                prompt,
                ns,
                "state.blood",
                "state_tests.blood",
                base_src,
                ref_src,
                test_src,
                allowed_caps=[],
            )
        )
    return tasks


def _category_d_parity_tasks() -> list[dict]:
    """6 matched cross-language tasks across Blood, Rust (#![forbid(unsafe_code)]), and Python."""
    parity_specs = [
        (
            "d01_canonical_u64",
            "Canonical unsigned integer parsing",
            "Parse an unsigned base-10 integer, rejecting empty strings, signs, whitespace, and leading zeros (except single `0`).",
            'Return the parsed u64. Use Refused reason "bad" for malformed or overflowing input and '
            'reason "noncanon" when parsing succeeds but the decimal representation differs.',
            (
                'namespace parity_d01\npriv struct Refused { reason: str }\npriv fn parse_canon(raw: str) -> u64 fails { Refused } {\n    std.num.parse_u64(raw) catch { std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "bad" } }\n}\n',
                'namespace parity_d01\npriv struct Refused { reason: str }\npriv fn parse_canon(raw: str) -> u64 fails { Refused } {\n    let n = std.num.parse_u64(raw) catch { std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "bad" } }\n    if raw != "$n" { fail Refused { reason: "noncanon" } }\n    n\n}\n',
                'namespace parity_d01\ntest "checks_d01" {\n    assert (try parse_canon("0")) is .Ok(0)\n    assert (try parse_canon("007")) is .Err(Refused { reason: "noncanon" })\n}\n',
            ),
            (
                '#![forbid(unsafe_code)]\npub fn parse_canon(raw: &str) -> Result<u64, &\'static str> {\n    raw.parse::<u64>().map_err(|_| "bad")\n}\n',
                '#![forbid(unsafe_code)]\npub fn parse_canon(raw: &str) -> Result<u64, &\'static str> {\n    let n = raw.parse::<u64>().map_err(|_| "bad")?;\n    if n.to_string() != raw { return Err("noncanon"); }\n    Ok(n)\n}\n',
                '#[test]\nfn checks_d01() {\n    assert_eq!(parse_canon("0"), Ok(0));\n    assert_eq!(parse_canon("007"), Err("noncanon"));\n}\n',
            ),
            (
                "def parse_canon(raw: str) -> int:\n    return int(raw)\n",
                'def parse_canon(raw: str) -> int:\n    if not raw.isdigit() or not raw.isascii():\n        raise ValueError("bad")\n    val = int(raw)\n    if str(val) != raw:\n        raise ValueError("noncanon")\n    return val\n',
                'import pytest\nfrom solution import parse_canon\ndef test_d01():\n    assert parse_canon("0") == 0\n    with pytest.raises(ValueError, match="noncanon"):\n        parse_canon("007")\n',
            ),
        ),
        (
            "d02_strict_bool",
            "Strict boolean flag parser",
            "Accept only lowercase `true` or `false` (trimmed); reject empty strings and typos such as `flase`.",
            'Return the corresponding bool after trimming. Fail with Refused reason "invalid" on '
            'rejection.',
            (
                "namespace parity_d02\npriv struct Refused { reason: str }\npriv fn parse_flag(raw: str) -> bool fails { Refused } {\n    !raw.trim().is_empty()\n}\n",
                'namespace parity_d02\npriv struct Refused { reason: str }\npriv fn parse_flag(raw: str) -> bool fails { Refused } {\n    let t = raw.trim()\n    if t == "true" { return true }\n    if t == "false" { return false }\n    fail Refused { reason: "invalid" }\n}\n',
                'namespace parity_d02\ntest "checks_d02" {\n    assert (try parse_flag(" false ")) is .Ok(false)\n    assert (try parse_flag("flase")) is .Err(Refused { reason: "invalid" })\n}\n',
            ),
            (
                "#![forbid(unsafe_code)]\npub fn parse_flag(raw: &str) -> Result<bool, &'static str> {\n    Ok(!raw.trim().is_empty())\n}\n",
                '#![forbid(unsafe_code)]\npub fn parse_flag(raw: &str) -> Result<bool, &\'static str> {\n    match raw.trim() { "true" => Ok(true), "false" => Ok(false), _ => Err("invalid") }\n}\n',
                '#[test]\nfn checks_d02() {\n    assert_eq!(parse_flag(" false "), Ok(false));\n    assert_eq!(parse_flag("flase"), Err("invalid"));\n}\n',
            ),
            (
                "def parse_flag(raw: str) -> bool:\n    return bool(raw.strip())\n",
                'def parse_flag(raw: str) -> bool:\n    t = raw.strip()\n    if t == "true": return True\n    if t == "false": return False\n    raise ValueError("invalid")\n',
                'import pytest\nfrom solution import parse_flag\ndef test_d02():\n    assert parse_flag(" false ") is False\n    with pytest.raises(ValueError):\n        parse_flag("flase")\n',
            ),
        ),
        (
            "d03_cap_subset",
            "Capability allowlist verification",
            "Reject any requested capability that is not explicitly listed in `allowed`.",
            'Use exact string equality. Return true on success and fail with Refused reason "denied" '
            'on rejection.',
            (
                "namespace parity_d03\npriv struct Refused { reason: str }\npriv fn verify_caps(allowed: Vec<str>, requested: Vec<str>) -> bool fails { Refused } {\n    true\n}\n",
                'namespace parity_d03\npriv struct Refused { reason: str }\npriv fn verify_caps(allowed: Vec<str>, requested: Vec<str>) -> bool fails { Refused } {\n    let s = Set.new<str>()\n    for a in allowed { s.insert(a.clone()) }\n    for r in requested { if !s.contains(r) { fail Refused { reason: "denied" } } }\n    true\n}\n',
                'namespace parity_d03\ntest "checks_d03" {\n    assert (try verify_caps([".Fs"], [".Net"])) is .Err(Refused { reason: "denied" })\n    assert (try verify_caps([".Fs"], [".Fs"])) is .Ok(true)\n}\n',
            ),
            (
                "#![forbid(unsafe_code)]\npub fn verify_caps(_allowed: &[&str], _requested: &[&str]) -> Result<bool, &'static str> {\n    Ok(true)\n}\n",
                '#![forbid(unsafe_code)]\npub fn verify_caps(allowed: &[&str], requested: &[&str]) -> Result<bool, &\'static str> {\n    for r in requested { if !allowed.contains(r) { return Err("denied"); } }\n    Ok(true)\n}\n',
                '#[test]\nfn checks_d03() {\n    assert_eq!(verify_caps(&[".Fs"], &[".Net"]), Err("denied"));\n    assert_eq!(verify_caps(&[".Fs"], &[".Fs"]), Ok(true));\n}\n',
            ),
            (
                "def verify_caps(allowed: list[str], requested: list[str]) -> bool:\n    return True\n",
                'def verify_caps(allowed: list[str], requested: list[str]) -> bool:\n    allow_set = set(allowed)\n    for r in requested:\n        if r not in allow_set: raise ValueError("denied")\n    return True\n',
                'import pytest\nfrom solution import verify_caps\ndef test_d03():\n    assert verify_caps([".Fs"], [".Fs"]) is True\n    with pytest.raises(ValueError):\n        verify_caps([".Fs"], [".Net"])\n',
            ),
        ),
        (
            "d04_monotonic_rollback",
            "Append-only rollback revision counter",
            "Reject target >= rev; otherwise return rev + 1 so history stays monotonic.",
            'Fail with Refused reason "invalid" on rejection. Assume the increment fits u64.',
            (
                "namespace parity_d04\npriv struct Refused { reason: str }\npriv fn rollback_rev(rev: u64, target: u64) -> u64 fails { Refused } {\n    target\n}\n",
                'namespace parity_d04\npriv struct Refused { reason: str }\npriv fn rollback_rev(rev: u64, target: u64) -> u64 fails { Refused } {\n    if target >= rev { fail Refused { reason: "invalid" } }\n    rev + 1\n}\n',
                'namespace parity_d04\ntest "checks_d04" {\n    assert (try rollback_rev(4, 1)) is .Ok(5)\n    assert (try rollback_rev(4, 4)) is .Err(Refused { reason: "invalid" })\n}\n',
            ),
            (
                "#![forbid(unsafe_code)]\npub fn rollback_rev(_rev: u64, target: u64) -> Result<u64, &'static str> {\n    Ok(target)\n}\n",
                '#![forbid(unsafe_code)]\npub fn rollback_rev(rev: u64, target: u64) -> Result<u64, &\'static str> {\n    if target >= rev { return Err("invalid"); }\n    Ok(rev + 1)\n}\n',
                '#[test]\nfn checks_d04() {\n    assert_eq!(rollback_rev(4, 1), Ok(5));\n    assert_eq!(rollback_rev(4, 4), Err("invalid"));\n}\n',
            ),
            (
                "def rollback_rev(rev: int, target: int) -> int:\n    return target\n",
                'def rollback_rev(rev: int, target: int) -> int:\n    if target < 0 or target >= rev: raise ValueError("invalid")\n    return rev + 1\n',
                "import pytest\nfrom solution import rollback_rev\ndef test_d04():\n    assert rollback_rev(4, 1) == 5\n    with pytest.raises(ValueError):\n        rollback_rev(4, 4)\n",
            ),
        ),
        (
            "d05_case_dedup",
            "ASCII case-insensitive duplicate rejection",
            "Reject duplicate entries ignoring ASCII case; return count on success.",
            'Fail with Refused reason "dup" on rejection.',
            (
                "namespace parity_d05\npriv struct Refused { reason: str }\npriv fn unique_count(items: Vec<str>) -> u64 fails { Refused } {\n    items.len()\n}\n",
                'namespace parity_d05\npriv struct Refused { reason: str }\npriv fn unique_count(items: Vec<str>) -> u64 fails { Refused } {\n    let s = Set.new<str>()\n    for x in items { if !s.insert(std.text.ascii_lower_str(x)) { fail Refused { reason: "dup" } } }\n    items.len()\n}\n',
                'namespace parity_d05\ntest "checks_d05" {\n    assert (try unique_count(["A", "a"])) is .Err(Refused { reason: "dup" })\n    assert (try unique_count(["A", "b"])) is .Ok(2)\n}\n',
            ),
            (
                "#![forbid(unsafe_code)]\npub fn unique_count(items: &[&str]) -> Result<usize, &'static str> {\n    Ok(items.len())\n}\n",
                '#![forbid(unsafe_code)]\nuse std::collections::HashSet;\npub fn unique_count(items: &[&str]) -> Result<usize, &\'static str> {\n    let mut s = HashSet::new();\n    for x in items { if !s.insert(x.to_ascii_lowercase()) { return Err("dup"); } }\n    Ok(items.len())\n}\n',
                '#[test]\nfn checks_d05() {\n    assert_eq!(unique_count(&["A", "a"]), Err("dup"));\n    assert_eq!(unique_count(&["A", "b"]), Ok(2));\n}\n',
            ),
            (
                "def unique_count(items: list[str]) -> int:\n    return len(items)\n",
                'def unique_count(items: list[str]) -> int:\n    seen: set[str] = set()\n    for x in items:\n        k = "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in x)\n        if k in seen: raise ValueError("dup")\n        seen.add(k)\n    return len(items)\n',
                'import pytest\nfrom solution import unique_count\ndef test_d05():\n    assert unique_count(["A", "b"]) == 2\n    with pytest.raises(ValueError):\n        unique_count(["A", "a"])\n',
            ),
        ),
        (
            "d06_reserve_floor",
            "Storage reserve floor admission",
            "Reject allocation if free_bytes < floor or free_bytes - needed < floor; return remaining bytes.",
            'Equality with the floor is allowed. Fail with Refused reason "floor" on rejection, '
            'including unsigned underflow.',
            (
                "namespace parity_d06\npriv struct Refused { reason: str }\npriv fn check_reserve(free_b: u64, needed: u64, floor_b: u64) -> u64 fails { Refused } {\n    free_b - needed\n}\n",
                'namespace parity_d06\npriv struct Refused { reason: str }\npriv fn check_reserve(free_b: u64, needed: u64, floor_b: u64) -> u64 fails { Refused } {\n    if free_b < floor_b || needed > free_b - floor_b { fail Refused { reason: "floor" } }\n    free_b - needed\n}\n',
                'namespace parity_d06\ntest "checks_d06" {\n    assert (try check_reserve(100, 30, 80)) is .Err(Refused { reason: "floor" })\n    assert (try check_reserve(100, 20, 80)) is .Ok(80)\n}\n',
            ),
            (
                "#![forbid(unsafe_code)]\npub fn check_reserve(free_b: u64, needed: u64, _floor_b: u64) -> Result<u64, &'static str> {\n    Ok(free_b.saturating_sub(needed))\n}\n",
                '#![forbid(unsafe_code)]\npub fn check_reserve(free_b: u64, needed: u64, floor_b: u64) -> Result<u64, &\'static str> {\n    if free_b < floor_b || needed > free_b - floor_b { return Err("floor"); }\n    Ok(free_b - needed)\n}\n',
                '#[test]\nfn checks_d06() {\n    assert_eq!(check_reserve(100, 30, 80), Err("floor"));\n    assert_eq!(check_reserve(100, 20, 80), Ok(80));\n}\n',
            ),
            (
                "def check_reserve(free_b: int, needed: int, floor_b: int) -> int:\n    return free_b - needed\n",
                'def check_reserve(free_b: int, needed: int, floor_b: int) -> int:\n    if free_b < floor_b or needed > free_b - floor_b: raise ValueError("floor")\n    return free_b - needed\n',
                "import pytest\nfrom solution import check_reserve\ndef test_d06():\n    assert check_reserve(100, 20, 80) == 80\n    with pytest.raises(ValueError):\n        check_reserve(100, 30, 80)\n",
            ),
        ),
    ]

    tasks: list[dict] = []
    for slug, title, prompt, blood_contract, blood_t, rust_t, py_t in parity_specs:
        tasks.append(
            _blood_task(
                f"blood_{slug}",
                f"[Blood] {title}",
                "D_cross_language_parity",
                f"{prompt} {blood_contract}",
                f"parity_{slug}",
                "solution.blood",
                "solution_tests.blood",
                blood_t[0],
                blood_t[1],
                blood_t[2],
                allowed_caps=[],
            )
        )
        tasks.append(
            {
                "task_id": f"rust_{slug}",
                "title": f"[Rust] {title}",
                "category": "D_cross_language_parity",
                "language": "rust",
                "blood_version": "",
                "prompt": f"{prompt} Keep `#![forbid(unsafe_code)]`.",
                "editable_files": ["src/lib.rs"],
                "protected_files": ["Cargo.toml", "tests/parity.rs"],
                "allowed_caps": [],
                "requires_native": False,
                "requires_verify": False,
                "baseline_files": {
                    "Cargo.toml": (
                        f'[package]\nname = "rust_{slug}"\nversion = "0.1.0"\nedition = "2021"\n'
                    ),
                    "src/lib.rs": rust_t[0],
                    "tests/parity.rs": f"use rust_{slug}::*;\n\n{rust_t[2]}",
                },
                "reference_files": {
                    "src/lib.rs": rust_t[1],
                },
            }
        )
        tasks.append(
            {
                "task_id": f"python_{slug}",
                "title": f"[Python] {title}",
                "category": "D_cross_language_parity",
                "language": "python",
                "blood_version": "",
                "prompt": prompt,
                "editable_files": ["solution.py"],
                "protected_files": ["test_solution.py"],
                "allowed_caps": [],
                "requires_native": False,
                "requires_verify": False,
                "baseline_files": {
                    "solution.py": py_t[0],
                    "test_solution.py": py_t[2],
                },
                "reference_files": {
                    "solution.py": py_t[1],
                },
            }
        )
    return tasks


def main() -> None:
    SUITE_DIR.mkdir(parents=True, exist_ok=True)
    all_tasks = (
        _category_a_tasks() + _category_b_tasks() + _category_c_tasks() + _category_d_parity_tasks()
    )
    for task in all_tasks:
        out = SUITE_DIR / f"{task['task_id']}.json"
        out.write_text(json.dumps(task, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    by_lang: dict[str, int] = {}
    for t in all_tasks:
        by_lang[t["language"]] = by_lang.get(t["language"], 0) + 1
    print(f"Generated {len(all_tasks)} tasks in {SUITE_DIR}: {by_lang}")


if __name__ == "__main__":
    main()
