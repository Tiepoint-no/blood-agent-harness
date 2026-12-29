## Blood 0.0.26 Development Loop

1. Before writing any helper, query the installed compiler offline: `blood map --sig 'std.*<kw>*'`, `blood show --sig --docs <sym>`, and `blood guide std|effects|traps|testing`.
2. Preserve the workspace's existing `package.blood` `toolchain` pin and minimum `caps` (never alter `toolchain` unless explicitly asked to upgrade). Note `BLOOD_DAEMON*` flags were removed in `0.0.26`.
3. Run fast structured checks first: `blood --frozen --read-only-store --json check` and `blood --frozen lint --json`.
4. Run pure and property tests in the VM first (`blood --frozen test --engine vm --skip-tag native`), then native tests only when host capabilities are needed (`blood --frozen test --engine native --release`).
5. Upgrade earlier packages via `blood pkg update`, `blood rewrite --to 0.0.26 --from 0.0.25`, and `blood rewrite --to 0.0.26 --from 0.0.25 --apply`.
