## Blood 0.0.27 essentials

- Preserve signatures, namespace, effects and caps. Use `let` for all locals, `mut` for mutable parameters and call arguments.
- For different outcomes per failure, put one exhaustive `catch` directly after the call. Each arm can yield a value or fail. Omit `??` in this pattern.
- For exact tokens with optional suffixes, match equality or include the delimiter in each prefix. Trust stated input guarantees. Skip unrelated parsing.
- Lowercase strings with `std.text.ascii_lower_str(s)`, bytes with `std.text.ascii_lower(b)`. Use typed `[]` for vectors. Join strings by interpolation or `s.push(part)`. Avoid string `+` and `+=`.
- Keep it short. Return only complete `blood file=PATH` blocks with a closing fence.
