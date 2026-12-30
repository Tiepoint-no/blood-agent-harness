# Blood 0.0.27 Agent Skill

## Blood 0.0.27 essentials

- Declare locals with plain `let`. Reassign them directly. Write `let i: u64 = 0` then `i += 1` on the next line. Reserve `mut` for mutable parameters and call arguments.
- Indexing can borrow. Copy u64 directly, e.g. `let n = xs[i]`. Clone escaping strings, e.g. `let name = names[i].clone()`. Finish borrowing before changing the owner.
- Use dotted paths and variants (`std.num.parse_u64`, `.Some(x)`, `.None`, `.Ok(v)`, `.Err(e)`). In patterns `{ CONST }` binds a local. Match a constant with `{ CONST: CONST }`.
- Use `fails { E }` and `needs { std.sys.Fs }` after the return type. Preserve package, toolchain and caps. Root grants require `source: .Blood` or `.Git { ... }`. Keep helpers `priv` to avoid unwired exports.
- Use the VM for seeded tape tests and native for host effects. Remove unused locals. A while loop yields (). Supply a typed result after it. Trace a singleton and check the state after the last update.
