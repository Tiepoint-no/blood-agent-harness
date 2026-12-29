# Contributing to blood-agent-harness

Thank you for helping keep this harness sharp as the Blood programming language matures from `0.0.x` toward `1.0`.

## High-Value Contributions

1. **New Blood Version Packs (`packs/blood-<semver>/`):**
   - Add sources under `pack_sources/<semver>/` (`upstream_skill.md`, `pitfalls.md`, `exemplars.md`, `stdlib_index.json`).
   - Build the pack with `blood-harness pack-build --probe-compiler --verify-snippets` so every fenced Blood snippet is verified by the pinned compiler.
   - Include the `blood-harness pack-upgrade` diff report in your PR description.
2. **Diagnostic Repair Hints (`diagnostics_map.json`):**
   - Add concise, non-redundant hints for recurring compiler errors or Rust/Swift/Go negative-transfer mistakes.
   - Remove hints once a newer Blood compiler emits an equally clear built-in diagnostic.
3. **Integrity-Gated Benchmark Tasks (`benchmarks/`):**
   - Every task MUST be synthetic and public-safe (no secrets, proprietary code, or network access).
   - Every task MUST pass `blood-harness check-tasks` (untouched baseline fails; known reference passes; protected test files and `package.blood` caps stay intact).
4. **Cross-Language Parity Tasks:**
   - Companion Rust and Python tasks matching a Blood task specification are especially welcome for fair head-to-head model comparisons.

## Local Checks Before Opening a PR

```bash
python3 -m pip install -e ".[dev]"
ruff check blood_agent_harness tests
pytest -q
```

Keep modules small, immutable, and free of non-stdlib runtime dependencies in `blood_agent_harness/`.
