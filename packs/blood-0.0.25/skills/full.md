# Blood 0.0.25 Agent Skill

## Blood 0.0.25 Negative-Transfer Pitfalls (Read First)

- Never write Rust `&mut x`: Blood passes mutable arguments with call-site `mut x`.
- Never write bare `Some(v)`, `None`, `Ok(v)`, or `Err(e)`: Blood enum variants require a leading dot (`.Some(v)`, `.None`, `.Ok(v)`, `.Err(e)`).
- Never use `Result<T, E>` or `use std::...`: Blood declares `namespace <name>`, accesses `std.*` directly, and uses `fails { ErrorType }` with `fail`, `?`, `try`, and `catch { ... }`.
- Never widen `caps: [...]` in `package.blood` beyond the task allowlist; declare ambient effects in function signatures via `needs { std.sys.Fs }`.
- Use `is` for pattern checks (`if x is .Some(v)` or `assert (try f()) is .Err(...)`) and `"$var"` / `"${expr}"` for string interpolation.
- Clone values explicitly when reusing owned strings or structs across collections (`value.clone()`), and use `..base.clone()` for struct update syntax.

## Editing Blood

Keep the original namespace, visibility, declarations, function names, parameter types, return type and effects. Replace the faulty body. Output the entire editable file, including unchanged declarations, in one `blood file=PATH` fence per file. Use the exact path supplied. Leave tests, package and toolchain untouched. No prose or shell commands.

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

priv fn spaces(s: str) -> u64 {
    let count: u64 = 0
    for i in 0..s.len() {
        if s.byte(i) == 32 { count += 1 }
    }
    count
}
```

- Write one statement per line. A function ends with its value. Use `return value` to exit early. Locals use `let` even when reassigned. Conditions use `&&`, `||`, `!`. Check unsigned bounds before subtracting.
- For `-> T fails { E }`, yield a T directly or write `fail E { field: value }`. A declared failure must be possible. Use `?` to propagate a compatible failure. A catch arm yields the success type or fails. Keep error names, fields and reason strings exact.
- A str uses byte offsets. Use `s.byte(i)` for a u8, `s[a..b]` at UTF-8 boundaries, `s.len()`, `s.trim()`, `s.contains(t)`, `s.starts_with(t)`, `s.ends_with(t)`, `s.split(t)` (Vec<str>), `std.text.ascii_lower_str(s)`, `std.text.is_ascii_digit(b)`. Strings use double quotes. Use `"$n"` for decimal and `"${row.name}"` for expressions. Append with `s.push(t)`.
- Index a vector only after a length check. Iterate directly with `for x in xs`. Use `let seen: Set<str> = Set.new()` and `seen.insert(x.clone())` (bool). Avoid iterator chains, imports, references and invented methods.
- When repairing, fix the earliest syntax or name error first. An unknown function in tests often means the implementation lost its namespace or declaration. For an assertion failure, trace the failing input, boundary and exact expected result. Reissue the complete corrected file.

## Idiomatic Blood 0.0.25 Exemplars

```blood
namespace example_check

priv struct Refused { reason: str }
priv struct Entry { path: str, size: u64 }

priv fn parse_size(raw: str) -> u64 fails { Refused } {
    let size = std.num.parse_u64(raw) catch {
        std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "invalid_size" }
    }
    if raw != "$size" { fail Refused { reason: "noncanonical_size" } }
    size
}

priv fn append_unique(item: Entry, mut seen: Set<str>, mut out: Vec<Entry>) fails { Refused } {
    let key = std.text.ascii_lower_str(item.path)
    if !seen.insert(key) { fail Refused { reason: "duplicate:${item.path}" } }
    out.push(item.clone())
}
```
