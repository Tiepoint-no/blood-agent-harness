## Blood 0.0.27 essentials

- Preserve signatures, namespace, effects and caps. Use plain `let` even for reassigned locals. Reserve `mut` for mutable parameters and call arguments.
- For different outcomes per failure, put one exhaustive `catch` directly after the call. Each arm can yield a value or fail. Omit `??` in this pattern.
- For exact tokens with optional suffixes, match equality or include the delimiter in each prefix. Trust stated input guarantees. Skip unrelated parsing.
- After truncation use the shortest direct solution. Return only complete `blood file=PATH` blocks with a closing fence.
