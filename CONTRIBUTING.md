# Contributing to blood-agent-harness

Thank you for helping keep this harness sharp as the Blood programming language matures from `0.0.x` toward `1.0`.

## High-Value Contributions

1. **New Blood Version Packs (`packs/blood-<semver>/`, e.g. `0.0.28+`):**
   - Add sources under `pack_sources/<semver>/` (`upstream_skill.md`, `pitfalls.md`, `exemplars.md`; `stdlib_index.json` is optional when using `--extract-stdlib`).
   - Build the pack with:
     ```bash
     blood-harness pack-build \
       --version <semver> \
       --probe-compiler \
       --extract-stdlib \
       --verify-snippets \
       --upstream-skill pack_sources/<semver>/upstream_skill.md \
       --pitfalls pack_sources/<semver>/pitfalls.md \
       --exemplars pack_sources/<semver>/exemplars.md \
       --out packs/blood-<semver>
     ```
   - Never modify an already-shipped older pack in-place unless fixing a verified bug in its generator; immutability keeps cross-version diffs reproducible.
   - Include the `blood-harness pack-upgrade` diff output in your PR description.
2. **Diagnostic Repair Hints (`blood_agent_harness/diagnostics.py`):**
   - Add concise, non-redundant hints for recurring compiler errors or Rust/Python/Go negative-transfer mistakes.
   - Keep hints grounded in public syntax rules without leaking hidden test values.
   - Remove hints once a newer Blood compiler emits an equally clear built-in diagnostic.
3. **Integrity-Gated Benchmark Tasks (`benchmarks/`):**
   - Every task MUST be synthetic and public-safe (no secrets, proprietary code, local paths, or network access).
   - Every task MUST pass `blood-harness check-tasks` (untouched baseline fails; known reference passes; protected test files and `package.blood` caps stay intact).
   - Keep `suite_v1` and `hard_v1` task contracts explicit: specify exact return values, boundary conditions, and `Refused.reason` strings openly.
4. **Cross-Language Parity Tasks:**
   - Companion Rust (`#![forbid(unsafe_code)]`) and Python (`pytest`) tasks matching a Blood specification are especially welcome for fair head-to-head model comparisons.

## Local Checks Before Opening a PR

```bash
python3 -m pip install -e ".[dev]"
ruff check blood_agent_harness tests scripts
pytest -q
```

Keep modules small, immutable, and free of non-stdlib runtime dependencies in `blood_agent_harness/`.
