# Blood 0.0.30 Agent Skill

## Blood 0.0.30 essentials

- Declare locals with plain `let`. Reassign them directly. Write `let i: u64 = 0` then `i += 1` on the next line. Reserve `mut` for mutable parameters and call arguments.
- Indexing can borrow. Clone strings you return, store or keep across iterations, e.g. `let name = names[i].clone()`. Finish borrowing before changing the owner.
- Use dotted paths and variants (`std.num.parse_u64`, `.Some(x)`, `.None`, `.Ok(v)`, `.Err(e)`). In patterns `{ CONST }` binds a local. Match a constant with `{ CONST: CONST }`.
- Use `fails { E }` and `needs { std.sys.Fs }` after the return type. Preserve package, toolchain and caps. Root grants require `source: .Blood` or `.Git { ... }`. Keep helpers `priv` to avoid unwired exports.
- In `0.0.30`, checkouts pinning an older toolchain require `BLOOD_TOOLCHAIN=local` or `blood rewrite --to 0.0.30`. New stdlib helpers include `std.slice.*`, `std.Vec.sorted_by_key`, and `std.url.QueryParams`. Use the VM for seeded tape tests and native for host effects. Remove unused locals before submitting.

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

## Idiomatic Blood 0.0.30 Exemplars

```blood
namespace example_v030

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
