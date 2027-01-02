# blood-agent-harness

[![CI](https://github.com/Tiepoint-no/blood-agent-harness/actions/workflows/ci.yml/badge.svg)](https://github.com/Tiepoint-no/blood-agent-harness/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)
[![Zero Runtime Dependencies](https://img.shields.io/badge/runtime%20deps-stdlib%20only-brightgreen.svg)](pyproject.toml)

**Version-adaptive, compiler-in-the-loop agent harness, multi-tier skill pack compiler, and integrity-gated cross-language LLM benchmark suite for the [Blood](https://blood-lang.org/) programming language.**

Blood is moving fast through pre-alpha (`0.0.25` → `0.0.26` → `0.0.27` → `0.0.28` → `0.0.30`). Baking a fast-moving language into model weights causes immediate weight rot. `blood-agent-harness` isolates language churn inside **SHA-256-locked, compiler-verified Toolchain Packs**, feeds models honest zero-leakage compiler and test feedback, and measures real accuracy across **Blood, Rust, and Python** with zero third-party runtime dependencies.

---

## Measured Results (Blood `0.0.30`, Frozen Model Weights, `2 Jan 2027`)

With zero weight changes, swapping to `packs/blood-0.0.30/` (`pack_sha256` prefix `083a4dc9d7ee`, `7,871` compiler-extracted stdlib symbols, `BLOOD_TOOLCHAIN=local`, exact per-turn token telemetry) and verifying live against `blood 0.0.30`:

| Model & Hardware | Benchmark | Harness Rev & Retry Setting | `pass@1` | `pass@4` | Mean Turns (Passed Only) | Notes (`0` fine-tuning) |
|---|---|---|---:|---:|---:|---|
| **Mistral 5 Flash** (4× RTX PRO 6000 Blackwell, `8K`/`4K`) | `suite_v1` (30 Blood) | `65172df` (`retries=1`) | **`28/30` (93.3%)** | **`30/30` (100.0%)** | `1.133` | `4m 42s`, `39,246` prompt / `18,772` completion tok (`0` 503s) |
| **Mistral 5 Flash** (4× RTX PRO 6000 Blackwell, `8K`/`4K`) | `hard_v1` (12 Blood) | `108f065` (pre-PR #21, `0`) | **`11/12` (91.7%)** | **`12/12` (100.0%)** | `1.083` | `3m 51s`, `15,160` prompt / `16,360` completion tok (`0` 503s) |
| **Mistral 5 Nano** (1× RTX PRO 6000 Blackwell, `8K`/`4K`) | `suite_v1` (30 Blood) | `65172df` (`retries=1`) | `26/30` (86.7%) | **`29/30` (96.7%)** | `1.172` | `8m 56s`, `0` compiler/logic failures (1 task hit 4K cap × 4) |
| **Mistral 5 Nano** (1× RTX PRO 6000 Blackwell, `8K`/`4K`) | `hard_v1` (12 Blood) | `108f065` (pre-PR #21, `0`) | `8/12` (66.7%) | **`12/12` (100.0%)** | `1.333` | `6m 19s`, 2 Turn-1 `finish_reason=length` hits passed on T2 (`0` 503s) |
| **GPT-OSS-20B** (70 W Intel Arc Pro B50, `16K`/`6,144`) | `hard_v1` (12 Blood) | `65172df` (`retries=1`) | `0/12` (0.0%) | **`10/12` (83.3%)** | `2.800` | `21m 54s`, 1 observed T1 `HTTP 503` retried (`n=1`) → T4 pass; `36` total turns |

*Methodology notes (`0.0.30`): `Mean Turns` averages only over passing tasks. The two Blackwell `hard_v1` rows executed on `108f065` before PR #21 existed (fail-fast `0` retries; zero `HTTP 503`s occurred on Blackwell). Blackwell routes enforced server-side `temperature=0` and `reasoning_effort=low`; `GPT-OSS-20B` ran at `temperature=0.1` with default reasoning. Token totals sum `HTTP 200` turns only (excluding the aborted Turn-1 `HTTP 503` on `GPT-OSS-20B`). An earlier contested single-slot `GPT-OSS-20B` `0.0.30` run (`108f065`) encountered six `220 ms` `HTTP 429` busy-slot rejections (`4/12` overall, `4/6` on unblocked tasks) and is excluded from the clean table above.*

---

## Earlier Baseline (Pinned Blood `0.0.26`, Frozen Model Weights)

All runs below used frozen model weights (zero fine-tuning), sealed repair feedback (hidden test assertion values stripped from repair turns; protected test files SHA-256 locked), and live `blood 0.0.26`, `cargo`, and `pytest` verification on 30–31 December 2026:

### `hard_v1` — 12 Algorithmic Blood Tasks (Event Streams, Stateful Parsing, Algorithms)

| Model & Hardware | Context | Raw (1 turn) | Checked Example (1 turn) | Checked Example (4 turns) | Failure Buckets on 4-Turn Run (`pass / comp / logic / fmt / transport`) |
|---|---|---:|---:|---:|---|
| **Mistral 5 Flash** (4× RTX PRO 6000 Blackwell) | `8K` | `0/12` (0.0%) | **`11/12` (91.7%)** | **`12/12` (100.0%)** | `12 / 0 / 0 / 0 / 0` (mean `1.08` turns, `227.1 s`) |
| **Mistral 5 Nano** (1× RTX PRO 6000 Blackwell) | `8K` | `0/12` (0.0%) | **`10/12` (83.3%)** | **`9/12` (75.0%)** | `9 / 0 / 0 / 3 / 0` (3 empty-at-4096 cap; `0` compiler/logic) |
| **GPT-OSS-20B** (70 W Intel Arc Pro B50) | `4K` | `0/12` (0.0%) | `1/12` (8.3%) | **`8/12` (66.7%)** | `8 / 0 / 0 / 0 / 4` (`4/4` Algorithms; 4 context-cap `HTTP 503`) |
| **Qwen2.5-Coder-7B** (RTX 2080 Ti) | `8K` | `0/12` (0.0%) | `0/12` (0.0%) | **`0/12` (0.0%)** | `0 / 10 / 2 / 0 / 0` |

### `suite_v1` — 30 Blood Tasks + 12 Matched Rust & Python Parity Tasks (`42` Total)

| Model & Hardware | Raw Blood (1 turn) | Checked Blood (1 turn) | Checked Blood (4 turns) | All 42 Tasks (4 turns) | Failure Buckets on 4-Turn Run (`pass / comp / logic / fmt / transport`) |
|---|---:|---:|---:|---:|---|
| **Mistral 5 Flash** (4× RTX PRO 6000 Blackwell) | `15/30` (50.0%) | **`27/30` (90.0%)** | `28/30` (93.3%) | **`40/42` (95.2%)** | `40 / 0 / 0 / 2 / 0` (Python `6/6`, Rust `6/6`; 2 empty-at-4096 cap) |
| **Mistral 5 Nano** (1× RTX PRO 6000 Blackwell) | `11/30` (36.7%) | `26/30` (86.7%) | `27/30` (90.0%) | **`39/42` (92.9%)** | `39 / 0 / 0 / 3 / 0` (Python `6/6`, Rust `6/6`; 3 empty-at-4096 cap) |
| **GPT-OSS-20B** (70 W Intel Arc Pro B50) | `5/30` (16.7%) | `24/30` (80.0%) | **`30/30` (100.0%)** | `38/42` (90.5%) | `38 / 3 / 0 / 0 / 1` (Blood `30/30`, Python `5/6`, Rust `3/6`) |
| **Qwen2.5-Coder-7B** (RTX 2080 Ti) | `5/30` (16.7%) | `15/30` (50.0%) | `20/30` (66.7%) | `26/42` (61.9%) | `26 / 10 / 6 / 0 / 0` (Blood `20/30`, Python `4/6`, Rust `2/6`) |

*Methodology notes: Single run per cell at default gateway decoding settings (so separate single-run cells, such as Nano's `10/12` 1-turn vs `9/12` 4-turn on `hard_v1`, can vary non-monotonically when borderline tasks hit the output cap); `suite_v1` and `hard_v1` are reported separately because they have different denominators; Rust and Python parity tasks in `suite_v1` do not receive an equivalent Blood skill card. Blackwell `suite_v1` and `hard_v1` runs above were collected prior to `EmptyOutputLimitError` turn recovery (`FORMAT_EMPTY_AT_LIMIT`), when an empty response at the `4,096`-token completion cap halted immediately on that turn. On a separate live `blood 0.0.28` + `packs/blood-0.0.28` verification slice (Category D, 6 Blood parity tasks repinned to `0.0.28`), `GPT-OSS-20B` scored `5/6` Turn 1 (`83.3%`) and `6/6` Turn 4 (`100.0%`, `0` errors) with zero weight changes.*

---

## How This Fits the Blood Ecosystem (as of 2 Jan 2027)

Blood has a rapidly growing community toolchain. `blood-agent-harness` credits and composes existing tools rather than reinventing them:

| Ecosystem Project | What It Solves Well | How `blood-agent-harness` Relates to It |
|---|---|---|
| [`anomalyco/blood`](https://github.com/anomalyco/blood) | Self-hosting compiler (`v0.0.30`), offline `blood guide` / `blood map --sig` / `blood show --sig --docs`, `--json`, `--read-only-store`, `blood rewrite`, and canonical `skills/blood/` docs. | Upstream source of truth. `blood-harness pack-build --probe-compiler --extract-stdlib` introspects the installed compiler directly and compresses docs into token-budgeted tiers (`Micro` / `Compact` / `Full`). |
| [`lestercrafton/blood-preflight`](https://github.com/lestercrafton/blood-preflight) | Sub-millisecond pure-Blood static habit checker, multi-file `caps:` audit, SARIF output, and telemetry-stripping diagnostic normalizer. | Supported as an optional Stage 0 `--preflight-bin` hook; we also strip compiler telemetry (`work`/`causes`/`answers`/`head`/`roots`) and deduplicate lint findings natively. |
| [`AndreaGriffiths11/blood-mcp`](https://github.com/AndreaGriffiths11/blood-mcp) | Pure-Blood stdio MCP server for live compiler diagnostics, `blood show`, `blood guide`, and `AGENTS.md` checks. | We adopt its process-group timeout kill (`start_new_session` + `killpg`), `-` flag-injection refusal, and weekly upstream canary workflow pattern. |
| [`YAN-XBT/bloodmes`](https://github.com/YAN-XBT/bloodmes) | 14-tool Hermes Agent plugin with smart retry caps and VM-vs-native engine guidance. | We adopt its infrastructure-vs-model failure separation (missing `blood`/`clang`/toolchain/timeout never counted as logic failures) and VM-vs-native engine-mismatch hints. |
| [`s1mply-parad0x1cal/paradox-harness`](https://github.com/s1mply-parad0x1cal/paradox-harness) | Local-first, kernel-sandboxed coding agent harness written in Blood. | Agent runtime written *in* Blood; complementary to our evaluation harness and compiler-verified prompt packs. |
| [`marlonsena/dsh-blood`](https://github.com/marlonsena/dsh-blood) | DeepSeek Harness agent motor reimplemented in Blood with low idle memory. | Agent execution motor written *in* Blood; can be evaluated against our `suite_v1` and `hard_v1` benchmarks. |
| [`hashgraph-online/blood-scanner`](https://github.com/hashgraph-online/blood-scanner) | Static supply-chain security scanner, trust score (`0–100`), and SARIF GitHub Action (also powers [`hashgraph-online/awesome-blood`](https://github.com/hashgraph-online/awesome-blood)). | Supported as an optional `--scanner-bin` verification stage. |
| [`drunk-kraken/awesome-blood`](https://github.com/drunk-kraken/awesome-blood) | Curated Blood resources, tested examples, `AGENTS.md Lite`, and a docs MCP server. | Complementary community guides and docs MCP server. |
| [`ItIsCuthNotCup/bloodbag`](https://github.com/ItIsCuthNotCup/bloodbag) | Cross-agent installer for SHA-256-verified Blood CLI tools (`bgrep`, `bjq`, etc.). | Complementary tool-adoption layer. |
| [`lw-xiong/blood-anything`](https://github.com/lw-xiong/blood-anything) | Multi-language code porting CLI (`bleed` / `transfuse`) with differential replay. | Complementary porting CLI; inspires our differential cross-language parity in Category D. |
| [`lestercrafton/blood-cassette`](https://github.com/lestercrafton/blood-cassette) | Deterministic cassette replay and 5-class fault-injection harness written in Blood. | Complementary trace-replay harness. |

**The unique gap `blood-agent-harness` fills:** an open, zero-dependency, reproducible **LLM Coding Evaluation, Zero-Leakage Repair Loop, and Multi-Tier Harness-Ablation Suite** that quantifies `Raw` vs `Skill Pack` vs `Compiler-in-the-Loop Repair`, compares **`Blood` vs `Rust` vs `Python`** on identical specs, and upgrades cleanly across pre-alpha releases (`0.0.25 → 0.0.26 → 0.0.27 → 0.0.28 → 0.0.30 → ... → 1.0`) without touching model weights.

---

## 60-Second Quickstart

Requires **Python 3.11+** (stdlib only at runtime; `pytest` and `ruff` for dev). To run live Blood/Rust verification, install the matching [`blood`](https://blood-lang.org/) compiler and `cargo` on `PATH` (or pass `--blood-bin` / `--cargo-bin`).

```bash
git clone https://github.com/Tiepoint-no/blood-agent-harness.git
cd blood-agent-harness
python3 -m pip install -e ".[dev]"

# 1. Run unit tests and linter (works completely offline without blood installed)
ruff check blood_agent_harness tests scripts
pytest -q

# 2. Query stdlib signatures offline from a committed Toolchain Pack
blood-harness lookup --pack packs/blood-0.0.30 --kind map --query 'std.num.*'

# 3. Diff Blood 0.0.28 vs 0.0.30 packs (CLI flags + 7,871 stdlib symbols + snippets)
blood-harness pack-upgrade --from-pack packs/blood-0.0.28 --to-pack packs/blood-0.0.30
```

### Run Live Verification & Model Evaluations

```bash
# Verify baseline-fails / reference-passes integrity across all 42 suite_v1 tasks
blood-harness check-tasks \
  --pack packs/blood-0.0.30 \
  --tasks-dir benchmarks/suite_v1 \
  --language all

# Verify the 12 harder algorithmic Blood tasks
blood-harness check-tasks \
  --pack packs/blood-0.0.30 \
  --tasks-dir benchmarks/hard_v1 \
  --language blood

# Evaluate any OpenAI-compatible local or cloud model (`--tier raw|micro|compact|full`)
blood-harness run-eval \
  --pack packs/blood-0.0.30 \
  --tasks-dir benchmarks/hard_v1 \
  --language blood \
  --base-url http://127.0.0.1:8000/v1 \
  --model my-model \
  --tier compact \
  --max-turns 4 \
  --max-tokens 4096 \
  --max-transient-retries 1 \
  --out results/hard_v1.summary.json \
  --trajectories-out results/hard_v1.trajectories.jsonl
```

### Build a Pack for a New Blood Release (e.g. `0.0.31`)

```bash
blood-harness pack-build \
  --version 0.0.31 \
  --probe-compiler \
  --extract-stdlib \
  --verify-snippets \
  --upstream-skill pack_sources/0.0.31/upstream_skill.md \
  --pitfalls pack_sources/0.0.31/pitfalls.md \
  --exemplars pack_sources/0.0.31/exemplars.md \
  --out packs/blood-0.0.31
```

`pack-build --verify-snippets` compiles every fenced ` ```blood ` code example inside the generated skill cards against the pinned compiler and **fails closed** if any example stops compiling.

---

## Python API Example

```python
from pathlib import Path
from blood_agent_harness import (
    BloodVerificationRunner,
    OpenAICompatibleClient,
    RepairLoop,
    load_pack,
    load_tasks,
)

pack = load_pack(Path("packs/blood-0.0.26"))
tasks = load_tasks(Path("benchmarks/hard_v1"), language="blood")

verifier = BloodVerificationRunner(pack, blood_bin="blood", stage_timeout_s=30.0)
client = OpenAICompatibleClient(
    base_url="http://127.0.0.1:8000/v1",
    model_name="my-local-model",
    api_key="",
)

loop = RepairLoop(pack=pack, verifier=verifier, client=client, skill_tier="compact", max_turns=4)
outcome = loop.run_task(tasks[0], workspace=Path("/tmp/blood-eval-work"))
print(outcome.passed, outcome.turns_used, outcome.final_attempt.failure_bucket)
```

---

## Architecture & Repository Layout

- **Layer 1 — Stable Harness Engine (`blood_agent_harness/`):**
  - Fail-closed verification ladder (`optional blood-preflight` → `check` → `lint` → pure VM `test` → native `test` / `verify` → `optional blood-scanner`) with process-group timeout termination (`killpg`) and secret-stripped `offline_blood_env`.
  - String-aware `package.blood` capability ceiling guard (rejects comment bypasses, duplicate keys, toolchain tampering, and disallowed capability widening).
  - Protected-file SHA-256 tamper detection, zero-leakage test repair feedback (`blood_test_feedback` strips hidden test assertion values; `blood_compiler_feedback` quotes only editable source files), and read-only `CompilerLookupTool` (`map`, `show`, `guide`) with flag-injection guards.
  - 4-bucket failure accounting: `format_or_protocol`, `compiler_or_effect_or_cap`, `timeout_or_transport` (including missing compiler/toolchain/linker setup failures), and `logic_or_test_or_verify`.
- **Layer 2 — Immutable Toolchain Packs (`packs/blood-0.0.25/`, `packs/blood-0.0.26/`, `packs/blood-0.0.27/`, `packs/blood-0.0.28/`, `packs/blood-0.0.30/`):**
  - Deep-frozen, SHA-256-locked packs with probed CLI flags, 3-tier compiled skill cards (`micro <= 400t`, `compact <= 1200t`, `full <= 3000t`), compiler-extracted `stdlib_index.json` in `0.0.26+` (`7,871` symbols in `0.0.30`; `7,734` in `0.0.27` / `0.0.28`; `9` curated seed symbols in `0.0.25`), and `diagnostics_map.json`.
- **Layer 3 — Benchmarks & Generators (`benchmarks/`, `scripts/`):**
  - `benchmarks/suite_v1/`: **30 Blood tasks** across Categories A–D (parsers, effects/capabilities, stateful verification, cross-language parity) + **12 matched Rust and Python companions** (`42` tasks total).
  - `benchmarks/hard_v1/`: **12 harder Blood-only algorithmic tasks** across Categories E–G (Event streams: interval union, sliding peak, nested savepoints, saturating token bucket; Text parsing: quoted CSV, byte-counted frames, expression nesting, bounded postfix; Algorithms: weighted scheduling, minimum toll, edit distance, successor cycles).
  - `scripts/build_suite_v1.py` and `scripts/build_hard_v1.py`: deterministic benchmark generators.
  - `specs/`: design research notes on compact skill cards and negative transfer.

### Comparing Blood Runs

For multi-cell experiments, use the [resumable matrix runner](docs/benchmark-matrix.md). It checks model readiness, checkpoints individual replies, and runs verification in offline containers.

Keep task IDs, protected test files, and compiler versions identical across paired comparisons, and record the pack digest, compiler version, and harness commit. Report `suite_v1` (30 Blood / 42 all) and `hard_v1` (12 Blood) separately because they have different denominators. On repair turns, raw test diagnostics stay strictly in the local trajectory JSONL — treat saved trajectories as evaluation data.

---

## Security & Sandboxing

Capability checks and static scanners catch policy drift before execution, but **they do not replace OS-level isolation**. Whenever evaluating untrusted model-generated code, run `blood-harness` inside an unprivileged, networkless container. See [SECURITY.md](SECURITY.md).

## Contributing

Public pull requests are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines on adding Blood `0.0.29+` version packs, diagnostic repair hints, and integrity-gated benchmark tasks.

## License

Apache-2.0 — see [LICENSE](LICENSE).
