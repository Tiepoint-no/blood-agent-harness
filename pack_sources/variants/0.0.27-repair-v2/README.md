# Blood 0.0.27 repair candidate v2

This opt-in card shows how to initialize a flag, recognize success on the last iteration and fail explicitly when input runs out. It also covers state changes, transition costs and parsing boundaries. Only the skill text changes. Both repair variants share the shipped compiler, standard library index, diagnostic map, exemplars and harness feedback.

The [first repair variant](../0.0.27-repair/) remains available for pinned comparisons. Use a fresh output directory for v2 so both can be evaluated independently.

Run these commands from the repository root with the pinned Blood 0.0.27 executable on your PATH.

```bash
src=pack_sources/variants/0.0.27-repair-v2
base=packs/blood-0.0.27
out=results/blood-0.0.27-repair-v2
blood-harness pack-build --version 0.0.27 --probe-compiler --verify-snippets \
  --stdlib-index "$base/stdlib_index.json" --diagnostics-map "$base/diagnostics_map.json" \
  --upstream-skill "$src/upstream_skill.md" --pitfalls "$src/pitfalls.md" \
  --exemplars pack_sources/0.0.27/exemplars.md --out "$out" &&
cmp "$src/verified-manifest.json" "$out/manifest.json" &&
blood-harness pack-upgrade --from-pack "$base" --to-pack "$out"
```

Use `--pack "$out"` for the candidate only after the manifest matches. Keep the shipped pack at `packs/blood-0.0.27` for prior comparisons.
