## Idiomatic Blood 0.0.30 Exemplars

```blood
namespace example_v030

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
