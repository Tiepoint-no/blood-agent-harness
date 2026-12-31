# Blood 0.0.27 repair candidate v4

This opt-in pack shows how one exhaustive `catch` can recover from one parse failure and translate another. It also demonstrates matching a complete token or a prefix that includes a delimiter. A bare prefix can accidentally accept a longer token. For well-formed inputs the card encourages the shortest direct check of the requested conditions.

The variant uses its own diagnostics map. It recognizes syntax errors on typed parse arms, incomplete catches and catches made unreachable by a parse fallback. A filename such as `effects.blood` no longer triggers generic ambient effect advice on its own. The shared harness, shipped packs and [v3](../0.0.27-repair-v3/) are unchanged.

Run from the repository root with the pinned Blood 0.0.27 compiler on your PATH. Choose a fresh output directory.

```bash
src=pack_sources/variants/0.0.27-repair-v4
base=packs/blood-0.0.27
out=results/blood-0.0.27-repair-v4
blood-harness pack-build --version 0.0.27 --probe-compiler --verify-snippets \
  --stdlib-index "$base/stdlib_index.json" --diagnostics-map "$src/diagnostics_map.json" \
  --upstream-skill "$src/upstream_skill.md" --pitfalls "$src/pitfalls.md" \
  --exemplars pack_sources/0.0.27/exemplars.md --out "$out" &&
cmp "$src/verified-manifest.json" "$out/manifest.json" &&
blood-harness pack-upgrade --from-pack "$base" --to-pack "$out"
```

Select the candidate with `--pack "$out"` only after verifying the manifest. The compact card and feedback change together, so a comparison measures their combined effect.
