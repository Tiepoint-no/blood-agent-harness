## Summary
- What changed and why:

## Type of Change
- [ ] New Blood version pack (`packs/blood-<semver>/`)
- [ ] Diagnostic / repair loop improvement
- [ ] Benchmark task addition or contract fix
- [ ] Documentation / CI / maintenance

## Verification
- [ ] `ruff check blood_agent_harness tests scripts` passes
- [ ] `pytest -q` passes
- [ ] If adding a pack: `blood-harness pack-build --probe-compiler --extract-stdlib --verify-snippets` passed and `pack-upgrade` diff is pasted below
- [ ] If adding/editing tasks: `blood-harness check-tasks` passed (all baselines fail, all references pass)
- [ ] Verified no secrets, local paths, or private data were added
