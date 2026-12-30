# Changelog

All notable changes to `blood-agent-harness` are documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.3.0] - 2026-12-30

### Added
- **Immutable Blood `0.0.27` Toolchain Pack** (`packs/blood-0.0.27/`, `pack_sources/0.0.27/`): probed live against `blood 0.0.27` with `7,734` extracted stdlib symbols, `3/3` passing compiler-verified skill snippets, `772`-token compact skill card, and verified `0.0.26 -> 0.0.27` canary dry-run.
- **Harder 12-task algorithmic Blood suite** (`benchmarks/hard_v1/`, `scripts/build_hard_v1.py`): Categories E (Event streams), F (Text parsing), and G (Algorithms), all verified live (`12/12` baseline-fails / reference-passes).
- **Zero-leakage repair feedback & whole-file syntax checks** (`blood_agent_harness/diagnostics.py`): strips hidden test assertion values from repair turns, restricts compiler context strictly to editable files, preserves ownership remedies on plain `check`, and scans editable files for repeated Rust-transfer syntax habits (`let mut`, `usize`/`as`, unhandled `Vec.pop()`).
- **Missing-toolchain infrastructure classification**: Blood and rustup missing-toolchain errors classify under `timeout_or_transport` (infrastructure) rather than `compiler_or_effect_or_cap`.
- **Open-source community files**: `CHANGELOG.md`, `SECURITY.md`, GitHub issue/PR templates, and verified baseline results in `README.md`.

### Changed
- Tightened all 30 Blood task contracts in `benchmarks/suite_v1/` to make return values, boundary conditions, and `Refused.reason` precedence explicit.
- Replaced command-prose compact cards with compiler-checked example cards across `0.0.25`, `0.0.26`, and `0.0.27`.

## [0.2.0] - 2026-12-29

### Added
- Immutable Blood `0.0.26` Toolchain Pack (`packs/blood-0.0.26/`) with `7,724` compiler-extracted stdlib symbols.
- 42-task cross-language benchmark suite (`benchmarks/suite_v1/`: 30 Blood + 6 Rust + 6 Python).
- Blood `0.0.26` `query-v2` string-list diagnostic parser, nested `lint --json` span/suggestion parser, and multi-line VM test failure parser.
- Read-only `CompilerLookupTool` (`blood-harness lookup`) with offline fallback and flag-injection guards.
- Process-group timeout termination (`start_new_session` + `killpg`), secret-stripped `offline_blood_env`, optional `--preflight-bin` and `--scanner-bin` stages, and weekly upstream Blood canary workflow.

## [0.1.0] - 2026-12-29

### Added
- Initial version-adaptive Blood agent harness engine (`blood_agent_harness/`), immutable `packs/blood-0.0.25/`, capability ceiling guard, protected-file SHA-256 tamper detection, and 4 seed tasks.
