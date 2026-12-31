## Blood 0.0.27 essentials

- Initialize every local with `let name = value` or `let name: Type = value`. Reassign directly. Even nested loop counters and flags use plain `let`. Reserve `mut` for mutable parameters and call arguments.
- Match with the infix keyword `is`: `if opt is .Some(x) { return x }`. Only the variant takes a dot. Keep the payload binding inside the matching branch.
- Compare bytes with `":".byte(0)` or numeric codes. Use double quotes for strings. Indexing may borrow. Clone escaping strings and finish borrowing before mutation.
- Preserve namespace, signature, effects and caps. Keep helpers `priv`. A while loop yields (). After the last update, distinguish success from exhaustion. Trace a singleton and a success on the final step.
