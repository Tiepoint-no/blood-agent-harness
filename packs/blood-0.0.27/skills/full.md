# Blood 0.0.27 Agent Skill

## Blood 0.0.27 Negative-Transfer Pitfalls (Read First)

- Never write `let mut x`: Blood locals are mutable by default (`let i: u64 = 0; i += 1`).
- Never write Rust `&mut x`: Blood passes mutable arguments with call-site `mut x` or `move x`.
- Never write bare `Some(v)`, `None`, `Ok(v)`, or `Err(e)`: enum variants require a leading dot (`.Some(v)`, `.None`, `.Ok(v)`, `.Err(e)`).
- **Breaking since `v0.0.26` (`#7118`):** `{ CONST }` in patterns (`match`, `is`, `let`, `catch`, `quote`) always binds a local variable. Write `{ CONST: CONST }` to match a constant or unit variant.
- **Breaking in `v0.0.27`:** Root `Grant` entries in `package.blood` / `workspace.blood` require `source: .Blood` or `source: .Git { url, path? }`. `blood lint` `unwired_export` now checks library helpers unless marked `priv` or placed in `*_tests.blood`.
- Never use `Result<T, E>`, `use std::...`, `|x|` closures, `as u64`, `+` on `str`, `Vec.new<T>()`, or `[0; n]`: use `fails { E }` after `-> U`, dotted `std.*`, `{ x => ... }`, `x.to_u64()`, `s.push(t)`, `[]`, and `Vec.filled(n, 0)`.
- Never widen `caps: [...]` or change the `toolchain` pin in `package.blood`; declare ambient effects after `-> U` via `needs { std.sys.Fs }`.
- Use `--engine vm` for seeded `std.tape` / `Deterministic` tests and `--engine native` for host-effect (`Fs`, `Stdio`, `MemFs`) tests.

## Editing Blood

Preserve the namespace, declarations, signature, effects and editable path. Return only complete `blood file=PATH` blocks with a closing fence. Keep code short. Leave tests and package unchanged.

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

priv fn latest(samples: Vec<u64>) -> u64 fails { Fault } {
    let kept: Vec<u64> = []
    let i: u64 = 0
    while i < samples.len() {
        let n = samples[i]
        if n > 0 { kept.push(n) }
        i += 1
    }
    kept.pop() catch {
        std.NotFound {} => fail Fault { detail: "empty" }
    }
}

priv fn spaces(s: str) -> u64 {
    let count: u64 = 0
    for i in 0..s.len() {
        if s.byte(i) == 32 { count += 1 }
    }
    count
}
```

- Declare EVERY local with plain `let`, including reassigned counters and growing vectors. Use one statement per line. End a function with its value or exit early with `return value`. Use `&&`, `||`, `!`.
- Lengths, offsets and indices are u64. Use `xs[i]` directly after checking bounds. For tables, append cells in order to a flat vector and read `cells[row * width + col]`. No usize or cast operator.
- Guard unsigned arithmetic BEFORE evaluating it. Check subtraction order, compare an addend to remaining capacity, and for a nonzero factor compare against capacity divided by that factor before multiplying.
- For `-> T fails { E }`, yield T directly or `fail E { field: value }`. A declared failure must be possible. Use `?` only for compatible failures. Every Vec pop can raise std.NotFound even after a length check. Catch it and translate to an allowed error. Use typed catch arms and exact public reason strings.
- A str uses byte offsets. Use `s.byte(i)` for u8 and `s.byte(i).to_u64()` for arithmetic. Slice `s[a..b]` only at UTF-8 boundaries. Use `s.len()`, `s.trim()`, `s.contains(t)`, `s.starts_with(t)`, `s.ends_with(t)`, `s.split(t)` (Vec<str>), `std.text.ascii_lower_str(s)`, `std.text.is_ascii_digit(b)`. Use `"$n"` for decimal and `"${row.name}"` for expressions. Append with `s.push(t)`.
- Use `let seen: Set<str> = Set.new()` and `seen.insert(x.clone())` (bool). Avoid iterator chains and invented methods.
- Before sending, check EVERY binding uses plain `let`, every index uses u64 directly and every fallible call is handled. Fix all occurrences in one repair. Omit commentary and unused locals. Return the complete file with its closing fence.

## Idiomatic Blood 0.0.27 Exemplars

```blood
namespace example_v027

priv struct Refused { reason: str }
priv struct Entry { path: str, size: u64 }

priv fn parse_size(raw: str) -> u64 fails { Refused } {
    let size = std.num.parse_u64(raw) catch {
        std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "invalid_size" }
    }
    if raw != "$size" { fail Refused { reason: "noncanonical_size" } }
    size
}

priv fn sum_non_empty(items: Vec<Entry>) -> u64 {
    let total: u64 = 0
    for item in items {
        total += item.size
    }
    total
}
```
