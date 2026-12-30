# Blood 0.0.27 repair candidate

This opt-in skill uses the shipped 0.0.27 compiler, standard library index, diagnostic map and exemplars. Its local binding, checked arithmetic and loop examples differ from the shipped pack. The harness shares repair feedback across versions.

From the repository root, use the pinned Blood 0.0.27 executable on your PATH and a fresh output directory.

```bash
src=pack_sources/variants/0.0.27-repair
base=packs/blood-0.0.27
out=results/blood-0.0.27-repair
blood-harness pack-build --version 0.0.27 --probe-compiler --verify-snippets \
  --stdlib-index "$base/stdlib_index.json" --diagnostics-map "$base/diagnostics_map.json" \
  --upstream-skill "$src/upstream_skill.md" --pitfalls "$src/pitfalls.md" \
  --exemplars pack_sources/0.0.27/exemplars.md --out "$out" &&
cmp "$src/verified-manifest.json" "$out/manifest.json" &&
blood-harness pack-upgrade --from-pack "$base" --to-pack "$out"
```

Use `--pack "$out"` for the candidate only after the manifest matches. Keep the shipped pack at `packs/blood-0.0.27` for prior comparisons.
