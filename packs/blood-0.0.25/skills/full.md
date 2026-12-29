# Blood 0.0.25 Agent Skill

## Blood 0.0.25 Negative-Transfer Pitfalls (Read First)

- Never write Rust `&mut x`: Blood passes mutable arguments with call-site `mut x`.
- Never write bare `Some(v)`, `None`, `Ok(v)`, or `Err(e)`: Blood enum variants require a leading dot (`.Some(v)`, `.None`, `.Ok(v)`, `.Err(e)`).
- Never use `Result<T, E>` or `use std::...`: Blood declares `namespace <name>`, accesses `std.*` directly, and uses `fails { ErrorType }` with `fail`, `?`, `try`, and `catch { ... }`.
- Never widen `caps: [...]` in `package.blood` beyond the task allowlist; declare ambient effects in function signatures via `needs { std.sys.Fs }`.
- Use `is` for pattern checks (`if x is .Some(v)` or `assert (try f()) is .Err(...)`) and `"$var"` / `"${expr}"` for string interpolation.
- Clone values explicitly when reusing owned strings or structs across collections (`value.clone()`), and use `..base.clone()` for struct update syntax.

## Blood 0.0.25 Development Loop

1. Always keep `package.blood` pinned to `toolchain: "0.0.25"` and declare only the minimum required `caps`.
2. Run fast static checks first: `blood --frozen check` followed by `blood --frozen lint`.
3. Run pure logic tests in the hermetic VM before native builds: `blood --frozen test --engine vm --skip-tag native`.
4. Run native tests only when filesystem or I/O capabilities are needed: `blood --frozen test --engine native --release`.
5. Keep error types explicit (`priv struct Refused { reason: str }`) and propagate failures with `?` or translate them with `catch { ... }`.
6. Use `@derive(std.Json)` for JSON receipts and `std.json.Cursor.new(text)` for streaming JSON reads.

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
    out.push(item)
}
```
