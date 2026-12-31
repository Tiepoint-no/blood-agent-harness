# Blood 0.0.27 repair candidate v3

This opt-in card demonstrates binding an optional value with `is .Some(value)` and comparing bytes using a double-quoted string. Repair guidance covers local declarations, payload bindings and complete file output. The shared feedback, compilers, tasks and scoring rules stay unchanged.

Keep the [first variant](../0.0.27-repair/) and [v2](../0.0.27-repair-v2/) for prior comparisons. Build v3 in a fresh directory.

Run these commands from the repository root with the pinned Blood 0.0.27 executable on your PATH.

```bash
src=pack_sources/variants/0.0.27-repair-v3
base=packs/blood-0.0.27
out=results/blood-0.0.27-repair-v3
blood-harness pack-build --version 0.0.27 --probe-compiler --verify-snippets \
  --stdlib-index "$base/stdlib_index.json" --diagnostics-map "$base/diagnostics_map.json" \
  --upstream-skill "$src/upstream_skill.md" --pitfalls "$src/pitfalls.md" \
  --exemplars pack_sources/0.0.27/exemplars.md --out "$out" &&
cmp "$src/verified-manifest.json" "$out/manifest.json" &&
blood-harness pack-upgrade --from-pack "$base" --to-pack "$out"
```

Use `--pack "$out"` for the candidate only after the manifest matches. Keep the shipped pack at `packs/blood-0.0.27` for prior comparisons.
