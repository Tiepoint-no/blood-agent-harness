## Editing Blood

Keep the namespace, declarations, signature, effects and editable path. Return complete `blood file=PATH` blocks with a closing fence. Keep tests unchanged.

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

- Write one statement per line. End with a value or `return value`. Use `&&`, `||`, `!`. Use `fail E { field: value }` with exact public reasons in the specified order. Every declared failure must be possible. Use `?` for compatible failures. Handle `std.NotFound` on every vector pop.
- Check `i < xs.len()` before `xs[i]`. Indices are u64. Append flat table cells in order and read `cells[row * width + col]`. u64 overflow traps. Before computing `a * b`, check `b != 0 && a > room / b`. Guard subtraction too.
- `std.Overflow` from parsing is a parse failure. Check value limits only after parsing succeeds. Follow the contract for each reason.
- Use `s.byte(i)` for u8 and `.to_u64()` for arithmetic. Slice `s[a..b]` at UTF-8 boundaries. Use `s.trim()`, `s.contains(t)`, `s.starts_with(t)`, `s.ends_with(t)`, `s.split(t)`, `std.text.ascii_lower_str(s)`, `std.text.is_ascii_digit(b)`. Format decimals with `"$n"` and expressions with `"${row.name}"`. Append with `s.push(t)`.
- Use `let seen: Set<str> = Set.new()` and `seen.insert(x.clone())` (bool).
- Trace each operation separately. If two branches remove the same entry, check which value should survive. Include the cost of each transition before comparing alternatives.
- Derive offsets from literal lengths. Check field length and separator presence separately, in contract order.
- On repair, fix every occurrence. Replace obsolete local declarations with initialized plain `let`, including flags and counters. Preserve working branches. Omit commentary.
