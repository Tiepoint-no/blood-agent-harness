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

## Check an existing Blood package before a PR

From a trusted harness checkout with Python 3.11+ and Git, point the script at
a package directory in a Git worktree. Use a reviewed base commit containing
that package and a matching compiler and pack. Run only trusted packages or
use an isolated runner. The harness executes package tests.

```sh
BLOOD_BIN=/path/to/blood scripts/verify-change.sh /path/to/project/pkg HEAD packs/blood-0.0.30
```

Use HEAD for uncommitted edits. For a branch or CI job, fetch the base revision
and replace HEAD with the merge-base SHA. The script compares the entire working
package, including unstaged changes, against the committed manifest. It runs
without a model and never checks out the base. Missing history stops the check.

The script combines two optional flags on `blood-harness verify`.

- `--baseline-package FILE` checks the toolchain pin and capability ceiling against
  a separate manifest. An explicit `--allowed-caps` replaces that ceiling.
- `--strict-toolchain` requires the package pin, loaded pack and compiler version
  to agree before running stages. JSON includes the versions and pack digest.
  Version matching does not authenticate compiler binaries.

Exit 0 means the configured stages passed, 1 means verification failed and 2
indicates a setup error. Inspect stderr for Git failures. Review intentional
toolchain upgrades separately. Keep native tests and project-specific checks.
