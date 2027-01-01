# Blood 0.0.27 repair candidate v5

This opt-in pack adds a checked example of lowercasing a string, formatting a label and building a typed vector. It distinguishes the string and byte helpers. The diagnostics map gives targeted advice for invalid lowercase calls, vector constructors and string addition.

The [v4](../0.0.27-repair-v4/) examples for exhaustive parse handling and delimiter-aware matching remain in the compact card. The shipped packs, earlier variants, shared harness, tasks and scoring are unchanged.

Run from the repository root with the pinned Blood 0.0.27 compiler on your PATH. Choose a fresh output directory.

```bash
src=pack_sources/variants/0.0.27-repair-v5
base=packs/blood-0.0.27
out=results/blood-0.0.27-repair-v5
blood-harness pack-build --version 0.0.27 --probe-compiler --verify-snippets \
  --stdlib-index "$base/stdlib_index.json" --diagnostics-map "$src/diagnostics_map.json" \
  --upstream-skill "$src/upstream_skill.md" --pitfalls "$src/pitfalls.md" \
  --exemplars pack_sources/0.0.27/exemplars.md --out "$out" &&
cmp "$src/verified-manifest.json" "$out/manifest.json" &&
blood-harness pack-upgrade --from-pack "$base" --to-pack "$out"
```

Select the candidate with `--pack "$out"` only after verifying the manifest. The compact card and feedback change together, so a comparison measures their combined effect.
