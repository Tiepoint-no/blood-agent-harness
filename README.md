# blood-agent-harness

Version-adaptive, compiler-in-the-loop agent harness, multi-tier skill pack compiler, and integrity-gated cross-language LLM benchmark suite for the [Blood](https://blood-lang.org/) programming language (`0.0.25` → `0.0.26` → `0.0.27` → `1.0`).

## How This Fits the Blood Ecosystem (Not Reinventing What Exists)

Blood already has a strong community toolchain. `blood-agent-harness` credits and composes existing tools rather than duplicating them:

| Ecosystem Project | What It Solves Well | How `blood-agent-harness` Relates to It |
|---|---|---|
| [`anomalyco/blood`](https://github.com/anomalyco/blood) | Self-hosting compiler, offline `blood guide` / `blood map --sig` / `blood show --sig --docs`, `--json`, `--read-only-store`, `blood rewrite`, and canonical `94 KB` `skills/blood/` docs. | Upstream source of truth. `blood-harness pack-build --probe-compiler --extract-stdlib` introspects the installed compiler directly and compresses docs into token-budgeted tiers (`Micro` / `Compact` / `Full`). |
| [`lestercrafton/blood-preflight`](https://github.com/lestercrafton/blood-preflight) | Sub-millisecond (`0.035 ms`) pure-Blood static habit checker, multi-file `caps:` audit, and telemetry-stripping diagnostic normalizer. | Supported as an optional Stage 0 `--preflight-bin` hook; we also strip compiler telemetry (`work`/`causes`/`answers`/`head`/`roots`) and deduplicate dual v0+v1 `lint --json` natively. |
| [`AndreaGriffiths11/blood-mcp`](https://github.com/AndreaGriffiths11/blood-mcp) | Pure-Blood stdio MCP server for live compiler diagnostics, `blood show`, `blood guide`, and `AGENTS.md` checks. | We adopt its process-group timeout kill (`start_new_session` + `killpg`), `-` flag-injection refusal, and weekly upstream canary workflow pattern. |
| [`YAN-XBT/bloodmes`](https://github.com/YAN-XBT/bloodmes) | 14-tool Hermes Agent plugin with smart retry caps and VM-vs-native engine guidance. | We adopt its infrastructure-vs-model failure separation (missing `blood`/`clang`/timeout never counted as logic failures) and VM-vs-native engine-mismatch hints. |
| [`hashgraph-online/blood-scanner`](https://github.com/hashgraph-online/blood-scanner) | Static supply-chain security scanner, trust score (`0–100`), and SARIF GitHub Action. | Supported as an optional `--scanner-bin` verification stage. |
| [`ItIsCuthNotCup/bloodbag`](https://github.com/ItIsCuthNotCup/bloodbag) | Cross-agent installer for SHA-256-verified Blood CLI tools (`bgrep`, `bjq`, etc.). | Complementary tool-adoption layer. |
| [`lw-xiong/blood-anything`](https://github.com/lw-xiong/blood-anything) | Multi-language code porting CLI (`bleed` / `transfuse`) with differential replay. | Complementary porting CLI; inspires our differential cross-language test parity in Category D. |
| [`lestercrafton/blood-cassette`](https://github.com/lestercrafton/blood-cassette) | Deterministic cassette replay and fault-injection harness written in Blood. | Complementary trace-replay harness. |

**The unique gap `blood-agent-harness` fills:** an open, reproducible **LLM Coding Evaluation & Multi-Tier Harness-Ablation Suite** that measures how much of a local or cloud model's Blood coding accuracy comes from the language vs. the harness (`Raw Zero-Shot` vs. `Skill Pack` vs. `Compiler-in-the-Loop Repair` + `blood-harness lookup`), compares **`Blood` vs. `Rust` vs. `Python`** on identical specs, and adapts cleanly across pre-alpha releases (`0.0.25 → 0.0.26 → 0.0.27 → 1.0`) without weight rot.

## Architecture

- **Layer 1 — Stable Harness Engine (`blood_agent_harness/`):**
  - Fail-closed verification ladder (`optional blood-preflight` → `check` → `lint` → pure VM `test` → native `test` / `verify` → `optional blood-scanner`) with process-group timeout killing (`killpg`) and secret-stripped `offline_blood_env`.
  - String-aware `package.blood` capability ceiling guard (rejects comment bypasses, duplicate keys, toolchain tampering, and disallowed capability widening).
  - Protected-file SHA-256 tamper detection and read-only `CompilerLookupTool` (`blood map --sig`, `blood show --sig --docs`, `blood guide`) with flag-injection guards.
  - 4-bucket accounting: `format_or_protocol`, `compiler_or_effect_or_cap`, `timeout_or_transport` (including infrastructure/setup failures), and `logic_or_test_or_verify`.
  - Session-prefix-stable `Edit -> Verify -> Repair` loop over any OpenAI-compatible endpoint (zero runtime dependencies; Python 3.11+ stdlib only).
- **Layer 2 — Immutable Toolchain Packs (`packs/blood-0.0.25/`, `packs/blood-0.0.26/`, `packs/blood-0.0.27/`):**
  - Deep-frozen, SHA-256-locked packs with probed CLI flags, 3-flavor compiled prompt cards (`micro <= 400t`, `compact <= 1200t`, `full <= 3000t`), auto-extracted `stdlib_index.json`, and `diagnostics_map.json`.
  - Self-testing prompt rule: `blood-harness pack-build --verify-snippets` fails closed if any Blood code snippet in a skill card stops compiling on a newer compiler.
- **Layer 3 — Upgrade Dry-Runner & Benchmarks:**
  - `blood-harness pack-upgrade` diffs CLI flags, stdlib symbols, snippet checks, and canary `blood rewrite` + `blood check` results between versions.
  - `blood-harness check-tasks` enforces the pre-flight integrity gate before any model sees a task: **untouched baseline must fail**, **reference must stay within `editable_files`**, and **reference must pass**.
  - `benchmarks/suite_v1/` contains the original **30 Blood tasks** in categories A–D and **12 matched Rust and Python companions**.
  - `benchmarks/hard_v1/` adds **12 Blood-only tasks** in categories E–G. The combined Blood benchmark has **42 tasks**.

### Harder coding tasks

The extension tests interactions between rules. For example, an outer rollback
must undo an inner commit, and a length-prefixed payload can contain a delimiter.
Each task has a single editable file, a protected manifest with no capabilities,
and a protected VM test containing at least eight assertions.

| Category | Tasks |
|---|---|
| E · Event streams | Interval union, sliding peak, nested savepoints, saturating token bucket |
| F · Text parsing | Quoted fields, byte-counted frames, expression nesting, bounded postfix arithmetic |
| G · Algorithms | Weighted scheduling, minimum toll, edit distance, successor cycles |

Regenerate the extension with `python scripts/build_hard_v1.py`. Use
`--tasks-dir benchmarks/hard_v1 --language blood` to measure it separately.
To check the combined suite with the matching 0.0.26 compiler on PATH, run

```bash
suite=$(mktemp -d)
cp benchmarks/suite_v1/blood_*.json benchmarks/hard_v1/blood_*.json "$suite/"
blood-harness check-tasks --pack packs/blood-0.0.26 --tasks-dir "$suite" --language blood
```

Keep the task IDs and protected cases identical across each paired comparison.
Report the hard subset separately alongside the combined score. A 42-task
score and a historical 30-task score have different denominators.

### Comparing Blood runs

The 30 Blood prompts in `suite_v1` specify the required return values and exact
`Refused.reason` strings. Regenerate them with `python scripts/build_suite_v1.py`.
Changing a prompt changes the benchmark input. Compare both compiler versions
on the same revision and record the task digest, pack digests and harness commit.

On repair turns, Blood compiler context comes from editable files. Test feedback
can identify a reason string already quoted in the prompt. Raw test diagnostics
stay in the local trajectory, so treat saved trajectories as evaluation data.

## Quickstart

```bash
python3 -m pip install -e ".[dev]"
pytest -q
ruff check blood_agent_harness tests scripts

# Build or refresh an immutable Blood 0.0.26 Toolchain Pack directly from the compiler
blood-harness pack-build \
  --probe-compiler \
  --extract-stdlib \
  --verify-snippets \
  --upstream-skill pack_sources/0.0.26/upstream_skill.md \
  --pitfalls pack_sources/0.0.26/pitfalls.md \
  --exemplars pack_sources/0.0.26/exemplars.md \
  --out packs/blood-0.0.26

# Diff Blood 0.0.25 vs 0.0.26 packs (and optionally dry-run a canary workspace)
blood-harness pack-upgrade --from-pack packs/blood-0.0.25 --to-pack packs/blood-0.0.26

# Read-only signature lookup (works offline via pack stdlib_index or live blood CLI)
blood-harness lookup --pack packs/blood-0.0.26 --kind map --query 'std.num.*'

# Verify all 42 Blood, Rust, and Python tasks pass baseline-fails / reference-passes
blood-harness check-tasks --pack packs/blood-0.0.26 --tasks-dir benchmarks/suite_v1 --language all

# Evaluate any OpenAI-compatible local or cloud model (`--tier raw|micro|compact|full`)
blood-harness run-eval \
  --pack packs/blood-0.0.26 \
  --tasks-dir benchmarks/suite_v1 \
  --language all \
  --base-url http://127.0.0.1:8000/v1 \
  --model my-model \
  --tier compact \
  --max-turns 4
```

## Contributing

Public pull requests are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines on adding new Blood version packs (`0.0.27+`), diagnostic repair hints, and integrity-gated benchmark tasks.

## License

Apache-2.0 — see [LICENSE](LICENSE).
