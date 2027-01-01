## Checked Blood patterns

```blood
namespace example_meter

priv struct Fault { detail: str }

priv fn read_level(text: str) -> u64 fails { Fault } {
    let n = std.num.parse_u64(text) catch {
        std.Malformed { .. } => 1
        std.Overflow {} => fail Fault { detail: "range" }
    }
    if n == 0 { fail Fault { detail: "off" } }
    n
}

priv fn log_tag(tag: str) -> bool {
    tag == "log" || tag.starts_with("log.") || tag.starts_with("log-")
}

priv fn labels_for(key: str, n: u64) -> Vec<str> {
    let labels: Vec<str> = []
    let name = std.text.ascii_lower_str(key)
    labels.push("$name-$n")
    labels
}

priv fn fits(xs: Vec<u64>, limit: u64) -> bool {
    let total: u64 = 0
    let i: u64 = 0
    while i < xs.len() {
        let value = xs[i]
        if value > limit - total { return false }
        total += value
        i += 1
    }
    true
}

priv fn steps_to(xs: Vec<u64>, goal: u64) -> u64 fails { Fault } {
    let ready: bool = false
    let i: u64 = 0
    while i < xs.len() && !ready {
        if xs[i] >= goal { ready = true }
        i += 1
    }
    if !ready { fail Fault { detail: "missing" } }
    i
}

priv fn marker(s: str) -> u64 fails { Fault } {
    let pos: Option<u64> = .None
    let i: u64 = 0
    while i < s.len() {
        if s.byte(i) == ":".byte(0) {
            pos = .Some(i)
            break
        }
        i += 1
    }
    if pos is .Some(index) { return index }
    fail Fault { detail: "missing" }
}
```

- Use one statement per line. A loop yields (). After the last update, return a value or `fail` with the exact reason. Use `?` only for compatible failures. Give each parse failure its specified outcome.
- Use u64 indices. Guard bounds, subtraction and multiplication. Before `a * b`, check `b != 0 && a > room / b`. Count the final transition. Keep live state separate from snapshots.
- Clone escaping strings. Use `items[i].clone()`, `items.push(x)` and handle `std.NotFound {}` on pop. Match with infix `is .Some(x)`. Use double quotes, `s.byte(i).to_u64()`, `s[a..b]` at UTF-8 boundaries, `s.trim()`, `s.split(t)`, `s.ends_with(t)`, `std.text.is_ascii_digit(b)`.
- Keep helpers `priv`. Remove unused locals. Omit commentary.
