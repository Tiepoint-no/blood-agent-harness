## Editing Blood

Return complete `blood file=PATH` blocks with a closing fence. Edit only requested files. Keep code concise.

### Checked syntax

```blood
namespace example_meter

priv struct Fault { detail: str }

priv fn read_level(text: str) -> u64 fails { Fault } {
    let n = std.num.parse_u64(text) catch {
        std.Malformed { .. } => fail Fault { detail: "syntax" }
        std.Overflow {} => fail Fault { detail: "syntax" }
    }
    if n == 0 { fail Fault { detail: "off" } }
    n
}

priv fn fits(xs: Vec<u64>, limit: u64) -> bool {
    let total: u64 = 0
    let i: u64 = 0
    while i < xs.len() {
        let value = xs[i]
        if value > limit - total { return false }
        total += value
        i += 1
    }
    true
}

priv fn steps_to(xs: Vec<u64>, goal: u64) -> u64 fails { Fault } {
    let ready: bool = false
    let i: u64 = 0
    while i < xs.len() && !ready {
        if xs[i] >= goal { ready = true }
        i += 1
    }
    if !ready { fail Fault { detail: "missing" } }
    i
}

priv fn marker(s: str) -> u64 fails { Fault } {
    let pos: Option<u64> = .None
    let i: u64 = 0
    while i < s.len() {
        if s.byte(i) == ":".byte(0) {
            pos = .Some(i)
            break
        }
        i += 1
    }
    if pos is .Some(index) { return index }
    fail Fault { detail: "missing" }
}

priv fn except_last_nonempty(names: Vec<str>) -> Vec<str> fails { Fault } {
    let kept: Vec<str> = []
    let i: u64 = 0
    while i < names.len() {
        if names[i].len() > 0 { kept.push(names[i].clone()) }
        i += 1
    }
    kept.pop() catch {
        std.NotFound {} => fail Fault { detail: "empty" }
    }
    kept
}
```

- One statement per line. End with a value or `return value`. Use `fail E { field: value }` with exact reasons in contract order. Propagate compatible failures with `?`. Handle `std.NotFound` on pop.
- Check bounds before indexing. Use u64 indices. Flat tables use `cells[row * width + col]`. Include each transition cost before comparing paths. With snapshots, track the live value separately from saved values.
- Guard subtraction and multiplication. Before `a * b`, check `b != 0 && a > room / b`. Parsing overflow is a parse failure. Check value limits after parsing.
- `s.byte(i)` returns u8. Use `.to_u64()` for arithmetic. Slice `s[a..b]` at UTF-8 boundaries. Derive offsets from lengths. Use `s.trim()`, `s.split(t)`, `s.starts_with(t)`, `s.ends_with(t)`, `std.text.is_ascii_digit(b)`, `std.text.ascii_lower_str(s)`, `"$n"` and `s.push(t)`.
- On repair, change only broken logic. For obsolete declarations delete the modifier after every local `let`. Scan the entire result including newly added lines. Remove unused locals. For unbound payloads check the space before `is`. Return the complete file even after a truncated answer. Omit commentary.
