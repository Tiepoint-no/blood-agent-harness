# Blood 0.0.25 Agent Skill

## Blood 0.0.25 Negative-Transfer Pitfalls (Read First)

- Never write Rust `&mut x`: Blood passes mutable arguments with call-site `mut x`.
- Never write bare `Some(v)`, `None`, `Ok(v)`, or `Err(e)`: Blood enum variants require a leading dot (`.Some(v)`, `.None`, `.Ok(v)`, `.Err(e)`).
- Never use `Result<T, E>` or `use std::...`: Blood declares `namespace <name>`, accesses `std.*` directly, and uses `fails { ErrorType }` with `fail`, `?`, `try`, and `catch { ... }`.
- Never widen `caps: [...]` in `package.blood` beyond the task allowlist; declare ambient effects in function signatures via `needs { std.sys.Fs }`.
- Use `is` for pattern checks (`if x is .Some(v)` or `assert (try f()) is .Err(...)`) and `"$var"` / `"${expr}"` for string interpolation.
- Clone values explicitly when reusing owned strings or structs across collections (`value.clone()`), and use `..base.clone()` for struct update syntax.
