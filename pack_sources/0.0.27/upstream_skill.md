## Editing Blood

Keep the namespace, declarations, signature, effects and editable path. Return complete `blood file=PATH` blocks with a closing fence. Keep tests unchanged.

### Checked syntax

```blood
namespace example_meter

priv struct Fault { detail: str }

priv fn read_level(text: str) -> u64 fails { Fault } {
    let n = std.num.parse_u64(text) catch {
        std.Malformed { .. } => fail Fault { detail: "syntax" }
        std.Overflow {} => fail Fault { detail: "range" }
    }
    if n == 0 { fail Fault { detail: "off" } }
    n
}

priv fn labels(rows: Vec<str>) -> Vec<str> fails { Fault } {
    let out: Vec<str> = []
    for row in rows {
        let n = read_level(row)?
        out.push("level $n")
    }
    out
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
- Check `i < xs.len()` before `xs[i]`. Indices are u64. Append flat table cells in order and read `cells[row * width + col]`. Check subtraction order, remaining capacity before adding, and capacity divided by a nonzero factor before multiplying.
- Use `s.byte(i)` for u8 and `.to_u64()` for arithmetic. Slice `s[a..b]` at UTF-8 boundaries. Use `s.trim()`, `s.contains(t)`, `s.starts_with(t)`, `s.ends_with(t)`, `s.split(t)`, `std.text.ascii_lower_str(s)`, `std.text.is_ascii_digit(b)`. Format decimals with `"$n"` and expressions with `"${row.name}"`. Append with `s.push(t)`.
- Use `let seen: Set<str> = Set.new()` and `seen.insert(x.clone())` (bool).
- Keep answers short. Check every local uses plain `let`, every binding is read and every escaping string is owned. On repair preserve working code and fix all occurrences. Omit commentary.
