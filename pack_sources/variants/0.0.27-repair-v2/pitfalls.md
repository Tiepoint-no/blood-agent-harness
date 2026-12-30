## Blood 0.0.27 essentials

- Initialize every local with plain `let name = value` or `let name: Type = value`. Reassign directly, even inside loops. Reserve `mut` for mutable parameters and call arguments.
- Indexing can borrow. Copy u64 directly, e.g. `let n = xs[i]`. Clone escaping strings, e.g. `let name = names[i].clone()`. Finish borrowing before changing the owner.
- Use dotted paths and variants (`std.num.parse_u64`, `.Some(x)`, `.None`, `.Ok(v)`, `.Err(e)`). In patterns `{ CONST }` binds a local. Match a constant with `{ CONST: CONST }`.
- Use `fails { E }` and `needs { std.sys.Fs }` after the return type. Preserve package, toolchain and caps. Root grants require `source: .Blood` or `.Git { ... }`. Keep helpers `priv` to avoid unwired exports.
- Read every binding. A while loop yields (). After the last update, check whether you reached the goal or exhausted the input. Trace a singleton and a success on the final step. Never substitute a default result for a required failure.
