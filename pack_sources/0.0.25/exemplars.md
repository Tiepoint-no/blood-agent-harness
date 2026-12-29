## Idiomatic Blood 0.0.25 Exemplars

```blood
namespace example_check

priv struct Refused { reason: str }
priv struct Entry { path: str, size: u64 }

priv fn parse_size(raw: str) -> u64 fails { Refused } {
    let size = std.num.parse_u64(raw) catch {
        std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "invalid_size" }
    }
    if raw != "$size" { fail Refused { reason: "noncanonical_size" } }
    size
}

priv fn append_unique(item: Entry, mut seen: Set<str>, mut out: Vec<Entry>) fails { Refused } {
    let key = std.text.ascii_lower_str(item.path)
    if !seen.insert(key) { fail Refused { reason: "duplicate:${item.path}" } }
    out.push(item.clone())
}
```
