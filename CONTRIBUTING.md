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

With Python 3.11+ and Git, point the script from a trusted harness checkout at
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

The script uses `blood-harness verify --git-base REV`. It resolves REV locally,
reads the committed package manifest and runs strict verification on a temporary
copy of the working package. This includes untracked files and excludes Git
metadata and `.blood-cache`. Symlinks are preserved. A temporary copy is not
a sandbox. Only run trusted code. The JSON field `base_commit` identifies the
baseline, not the contents of your local edits.

To check a committed PR independently of staged, unstaged and untracked
files, resolve the candidate and base in the project checkout first.

```sh
head=$(git rev-parse --verify HEAD) || exit 2
[ "$(git rev-parse --is-shallow-repository)" = false ] || exit 2
base=$(git merge-base --all origin/main "$head") || exit 2
[ "$(printf '%s\n' "$base" | wc -l)" -eq 1 ] || exit 2
BLOOD_TOOLCHAINS=/path/to/versions /path/to/harness/scripts/verify-change.sh \
  --git-head "$head" pkg "$base"
```

The equivalent CLI options are `verify --git-head REV --git-base BASE`.
The harness reads the candidate package directly from local Git objects.
The JSON report records `head_commit`, the package subtree `head_tree` and
`base_commit`. Choose either `--staged` or `--git-head`. Both modes require
a local package directory and regular files. Neither checks out a revision.
Refresh the base ref separately when needed. Use full history and a single
merge base for this recipe. A shallow clone can return an older ancestor
even when the merge-base command succeeds.

Before committing a partially staged change, check the index from your shell.

```sh
BLOOD_TOOLCHAINS=/path/to/versions scripts/verify-change.sh --staged /path/to/project/pkg HEAD
```

This adds `--staged` to `verify --git-base REV`. Put `--native` after
`--staged` to include trusted native tests. The harness uses Git's
`write-tree` to snapshot the package index. This can add local Git objects
without changing staged content, branches or working files. The JSON
`staged_tree` identifies that package subtree. Only regular files are
supported. The harness copies raw blobs without checkout filters and omits
`.blood-cache`. Untracked files and unstaged fixes cannot affect the copy.
Resolve index conflicts first and unset any alternate `GIT_INDEX_FILE`.

### Run from a pre-commit hook

For a trusted repository, call the helper from your existing pre-commit hook
at the repository root. Replace `pkg` and the two absolute paths below.
Keep any other checks in the hook and propagate failures.

```sh
if git diff --cached --quiet --no-ext-diff --no-renames -- pkg; then
    :
else
    status=$?
    [ "$status" -eq 1 ] || exit "$status"
    BLOOD_TOOLCHAINS=/path/to/versions \
      /path/to/harness/scripts/verify-change.sh --staged --summary pkg HEAD || exit $?
fi
```

The optional `--summary` flag prints the staged tree prefix, any enforced
test counts on success, or the failed stage and first error on failure.
It keeps the exit status and limits each diagnostic line to 200 characters.
For full JSON, omit `--summary`. The same flag works on `blood-harness verify`.

Stage files with `git add` and run a plain `git commit`. The package must
already exist at HEAD. The harness accepts the default index path exported
by Git, including in linked worktrees. It refuses temporary indexes such
as those used by path-limited commits. No hook is installed automatically.

### Run from the package directory

You can also run the script from your package directory. The default pack
directory belongs to the harness checkout. Explicit paths are relative to
the directory where you run the command.

```sh
BLOOD_TOOLCHAINS=/path/to/versions /path/to/harness/scripts/verify-change.sh . HEAD
```

For existing workflows without Git, use the following CLI options.

- `--baseline-package FILE` checks the toolchain pin and capability ceiling against
  a separate manifest. An explicit `--allowed-caps` replaces that ceiling.
- `--strict-toolchain` requires the package pin, loaded pack and compiler version
  to agree before running stages. JSON includes the versions and pack digest.
  Version matching does not authenticate compiler binaries.

Exit 0 means the configured stages passed, 1 means verification failed and 2
indicates a setup error. Git failures appear in the JSON error field. Review intentional
toolchain upgrades separately. Keep native tests and project-specific checks.

### Work on packages with different compiler versions

Omit the pack argument to select it from the committed manifest. For example,
a base pin of `0.0.28` selects `packs/blood-0.0.28`. Set `BLOOD_TOOLCHAINS` to
a local directory containing `v0.0.28/blood` and any other required versions.

```sh
BLOOD_TOOLCHAINS=/path/to/versions scripts/verify-change.sh /path/to/project/pkg HEAD
```

With a single compiler, set `BLOOD_BIN` or use `blood` on PATH instead.
Setting both variables is an error. For a disposable workspace or native tests,
call the CLI directly with the trusted manifest saved outside the working copy.

```sh
blood-harness verify --workspace ./pkg --baseline-package ../base.blood \
  --packs-dir ./packs --toolchains-dir /path/to/versions --native
```

Either directory flag enables strict version checks and requires
`--baseline-package` or `--git-base`. Automatic selection accepts stable numeric versions only. It stops
on changed pins or missing versions without downloading or choosing a fallback.
Inspect `toolchain` in the JSON report for the baseline, package, compiler and
pack versions and the pack digest.

### Detect missing VM tests

If the project normally runs eight VM tests, require at least eight to pass.

```sh
BLOOD_MIN_VM_TESTS=8 scripts/verify-change.sh /path/to/project/pkg HEAD
```

The equivalent CLI option is `blood-harness verify --min-vm-tests 8` alongside
the usual workspace and pack options. Choose a positive minimum from a known
good run. Count only VM tests. Native-only tests run separately.

With the option enabled, a successful VM process must emit one complete Blood
summary. The picked, executed and passed counts must agree, with no failures,
skips or refusals. A missing, ambiguous or inconsistent summary fails the stage.
The JSON stage records `vm_tests.minimum` and `vm_tests.passed` (null if
unreadable). A count failure returns 1 even when the compiler exit code was 0.
The default behavior is unchanged. This check detects a drop in test count.
It cannot detect a replaced test or a weakened assertion.

### Check native tests separately

For trusted code, use `--native --min-native-tests 9` to require nine passes
in the full native suite, including tests excluded from the VM. The same
summary rules apply independently to each engine. Inspect `native_tests`
on the native stage. The minimum alone returns a setup error so that an
environment variable cannot enable native execution.

```sh
BLOOD_MIN_VM_TESTS=8 BLOOD_MIN_NATIVE_TESTS=9 \
  scripts/verify-change.sh --native /path/to/project/pkg HEAD
```

A disposable working copy does not sandbox native code. Run this only on a
trusted project with a trusted compiler.

### Check outgoing branches before a push

In a trusted checkout, a pre-push hook can run a project check for the
actual commits Git will send. The following example assumes the harness is
installed in your development environment and the target is local
`refs/remotes/origin/main`. Run it from the project root.

```sh
python3 -m blood_agent_harness.pre_push --path pkg -- ./scripts/check-pair.sh
```

The check receives two arguments, the outgoing commit and its unique merge
base with the target. For example, `check-pair.sh` could run the following.

```sh
#!/bin/sh
exec /path/to/harness/scripts/verify-change.sh --git-head "$1" --summary pkg "$2"
```

Use repeated `--path` options for other project inputs and `--target REF`
for a different local comparison ref. Refresh refs separately. The helper
reads Git's pre-push records on stdin, skips non-branch destinations and
deletions, and checks each distinct changed tip once. It stops on the first
failure. Shallow history and missing objects block verification. It checks
the net changes against the target, not every intermediate commit.
If other hooks also read stdin, preserve and replay the records for each.
No hook is installed and no native execution is enabled by default.
