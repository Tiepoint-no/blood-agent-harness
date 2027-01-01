# Blood 0.0.30 Agent Skill

## Blood 0.0.30 essentials

- Declare locals with plain `let`. Reassign them directly. Write `let i: u64 = 0` then `i += 1` on the next line. Reserve `mut` for mutable parameters and call arguments.
- Indexing can borrow. Clone strings you return, store or keep across iterations, e.g. `let name = names[i].clone()`. Finish borrowing before changing the owner.
- Use dotted paths and variants (`std.num.parse_u64`, `.Some(x)`, `.None`, `.Ok(v)`, `.Err(e)`). In patterns `{ CONST }` binds a local. Match a constant with `{ CONST: CONST }`.
- Use `fails { E }` and `needs { std.sys.Fs }` after the return type. Preserve package, toolchain and caps. Root grants require `source: .Blood` or `.Git { ... }`. Keep helpers `priv` to avoid unwired exports.
- In `0.0.30`, checkouts pinning an older toolchain require `BLOOD_TOOLCHAIN=local` or `blood rewrite --to 0.0.30`. New stdlib helpers include `std.slice.*`, `std.Vec.sorted_by_key`, and `std.url.QueryParams`. Use the VM for seeded tape tests and native for host effects. Remove unused locals before submitting.
