# blood-agent-harness

Version-adaptive, compiler-in-the-loop agent harness and integrity-gated benchmark suite for the [Blood](https://blood-lang.org/) programming language.

## Why This Exists

Pre-alpha languages like Blood (`0.0.25` → `1.0`) suffer from two opposing realities when paired with LLMs:

1. **Zero-shot negative transfer:** Blood looks close to Rust and Swift, so base models routinely hallucinate `&mut`, `Some()`, `Result<T, E>`, `use std::`, or `match`.
2. **Fast deterministic oracles:** Blood gives agents `blood check`, `blood lint`, hermetic pure-VM execution (`blood test --engine vm`), native release tests, typed `needs`/`fails` effects, finite-state `verify`, and explicit `package.blood` capability manifests.

Fine-tuning model weights on a moving pre-alpha language causes rapid syntax rot. This repository instead separates **version-agnostic harness mechanics** from **immutable, SHA-256-locked Toolchain Packs** (`packs/blood-<semver>/`) compiled directly from each Blood release, with every fenced Blood snippet verified by `blood check`.

## Architecture

- **Layer 1 — Stable Harness Engine (`blood_agent_harness/`):**
  - 4-stage deterministic verification ladder (`check` → `lint` → pure VM `test` → native `test` / `verify`).
  - `package.blood` capability ceiling guard (rejects disallowed capability widening or toolchain tampering).
  - Protected-file SHA-256 tamper detection.
  - 4-bucket accounting: `format_or_protocol`, `compiler_or_effect_or_cap`, `timeout_or_transport`, and `logic_or_test_or_verify`.
  - Session-prefix-stable `Edit -> Verify -> Repair` loop over any OpenAI-compatible endpoint (zero runtime dependencies; Python 3.11+ stdlib only).
- **Layer 2 — Immutable Toolchain Packs (`packs/blood-<semver>/`):**
  - Probed CLI capability matrix (`manifest.json`), 3-flavor compiled prompt cards (`micro`, `compact`, `full`), `stdlib_index.json`, and `diagnostics_map.json`.
  - Self-testing prompt rule: `blood-harness pack-build --verify-snippets` fails closed if any Blood code snippet in a skill card stops compiling on a newer compiler.
- **Layer 3 — Upgrade Dry-Runner & Benchmark Integrity Gate:**
  - `blood-harness pack-upgrade` diffs CLI flags, stdlib symbols, snippet checks, and optional canary `blood rewrite` + `blood check` results between versions.
  - `blood-harness check-tasks` enforces the pre-flight integrity gate before any model sees a task: **untouched baseline must fail** and **known reference must pass**.

## Quickstart

```bash
python3 -m pip install -e ".[dev]"
pytest -q
ruff check blood_agent_harness tests

# Build or refresh an immutable Blood 0.0.25 Toolchain Pack
blood-harness pack-build \
  --version 0.0.25 \
  --upstream-skill pack_sources/0.0.25/upstream_skill.md \
  --pitfalls pack_sources/0.0.25/pitfalls.md \
  --exemplars pack_sources/0.0.25/exemplars.md \
  --stdlib-index pack_sources/0.0.25/stdlib_index.json \
  --out packs/blood-0.0.25

# Verify a Blood workspace against a capability ceiling
blood-harness verify --pack packs/blood-0.0.25 --workspace path/to/pkg --allowed-caps .Fs .Stdio

# Evaluate an OpenAI-compatible local or cloud model
blood-harness run-eval \
  --pack packs/blood-0.0.25 \
  --tasks-dir benchmarks/seed \
  --base-url http://127.0.0.1:8000/v1 \
  --model my-model \
  --tier compact \
  --max-turns 4
```

## Contributing

Public pull requests are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines on adding new Blood version packs (`0.0.26+`), diagnostic repair hints, and R3-verified benchmark tasks.

## License

Apache-2.0 — see [LICENSE](LICENSE).
