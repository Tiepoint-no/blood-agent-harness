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
