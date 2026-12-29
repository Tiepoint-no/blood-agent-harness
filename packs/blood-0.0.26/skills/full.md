# Blood 0.0.26 Agent Skill

## Blood 0.0.26 Negative-Transfer Pitfalls (Read First)

- Never write `let mut x`: Blood locals are mutable by default (`let i: u64 = 0; i += 1`).
- Never write Rust `&mut x`: Blood passes mutable arguments with call-site `mut x` or `move x`.
- Never write bare `Some(v)`, `None`, `Ok(v)`, or `Err(e)`: enum variants require a leading dot (`.Some(v)`, `.None`, `.Ok(v)`, `.Err(e)`).
- **Breaking in `v0.0.26` (`#7118`):** `{ CONST }` in patterns (`match`, `is`, `let`, `catch`, `quote`) always binds a local variable. Write `{ CONST: CONST }` to match a constant or unit variant.
- Never use `Result<T, E>`, `use std::...`, `|x|` closures, `as u64`, `+` on `str`, `Vec.new<T>()`, or `[0; n]`: use `fails { E }` after `-> U`, dotted `std.*`, `{ x => ... }`, `x.to_u64()`, `s.push(t)`, `[]`, and `Vec.filled(n, 0)`.
- Never widen `caps: [...]` or change the `toolchain` pin in `package.blood`; declare ambient effects after `-> U` via `needs { std.sys.Fs }`.
- Use `--engine vm` for seeded `std.tape` / `Deterministic` tests and `--engine native` for host-effect (`Fs`, `Stdio`, `MemFs`) tests.

## Blood 0.0.26 Development Loop

1. Before writing any helper, query the installed compiler offline: `blood map --sig 'std.*<kw>*'`, `blood show --sig --docs <sym>`, and `blood guide std|effects|traps|testing`.
2. Preserve the workspace's existing `package.blood` `toolchain` pin and minimum `caps` (never alter `toolchain` unless explicitly asked to upgrade). Note `BLOOD_DAEMON*` flags were removed in `0.0.26`.
3. Run fast structured checks first: `blood --frozen --read-only-store --json check` and `blood --frozen lint --json`.
4. Run pure and property tests in the VM first (`blood --frozen test --engine vm --skip-tag native`), then native tests only when host capabilities are needed (`blood --frozen test --engine native --release`).
5. Upgrade earlier packages via `blood pkg update`, `blood rewrite --to 0.0.26 --from 0.0.25`, and `blood rewrite --to 0.0.26 --from 0.0.25 --apply`.

## Idiomatic Blood 0.0.26 Exemplars

```blood
namespace example_v026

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
