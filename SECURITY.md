# Security Policy

## Sandboxing Untrusted Model Code

`blood-agent-harness` enforces capability ceiling checks (`package.blood`), protected-file SHA-256 tamper detection, secret-stripped subprocess environments, leading-hyphen flag-injection rejection, and process-group timeout kills (`killpg`).

**These guards do not replace OS-level isolation.** Whenever you evaluate untrusted or LLM-generated code with `blood-harness verify` or `blood-harness run-eval` (especially with `verify --native`, tasks with `requires_native: true`, Rust `cargo test`, or Python `pytest`), execute the harness inside an unprivileged, networkless container with a read-only root filesystem and strict CPU/memory limits.

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories on [`Tiepoint-no/blood-agent-harness`](https://github.com/Tiepoint-no/blood-agent-harness/security/advisories) rather than opening a public issue. Include reproduction steps, affected version/commit SHA, and impact.
