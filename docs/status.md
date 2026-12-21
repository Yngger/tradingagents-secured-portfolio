# Project status

Last updated: 2026-12-21.

## Verification snapshot

| Check | Result |
|---|---|
| Offline suite | 1,597 passed, 1 skipped (optional `langchain_aws`), 100 subtests passed |
| New-module coverage (branch) | 90.82% (gate 85%) |
| New-module tests | 198 passed |
| Ruff (`src/`, `scripts/`) | clean |
| Bandit (`-ll`) | 0 medium/high findings |
| Dependency audit | no known vulnerabilities |
| Secret scan | clean |
| Requirements schema | 14 requirements valid |

## Requirements

| Group | Ids | Status |
|---|---|---|
| Functional / cost | FR-01, FR-02, FR-03, FR-04 | Implemented; Osborn idea-card debate, structural convergence, 8/8/3 cost levers, per-call token metering |
| Guardrails | GRD-01, GRD-02, GRD-03 | Implemented; deterministic, stdlib-only; wired as final graph node |
| Security | SEC-01, SEC-02, SEC-03, SEC-04 | Implemented; sanitisation, redaction, hash-chained audit, hardened API, SAST/deps/secret fixes |
| Quality | QA-01, QA-02 | Implemented; offline deterministic suite + coverage gate; paper-portfolio evaluator |
| Observability | OBS-01 | Implemented; request IDs, `/metrics`, `/readyz` audit check |

## Known limitations / next steps

1. Audit hash chain has no external anchor; a local attacker with code execution
   could recompute it (threat model §6).
2. Rate limiting and job state are in-process; multi-replica deployment needs a
   shared store/limiter (ADR 002).
3. Prompt-injection detection is pattern-based; the deterministic guardrail gate
   remains the primary integrity control.
4. API keys are static; add expiry/scopes and per-key token budgets for
   multi-user production use.
5. Paper-portfolio demo is synthetic and underperforms buy-and-hold by design of
   the 10% cap; real evaluation needs exported decisions and prices.
6. `api/runner.py` real graph runner is covered only by contract via injected
   runners offline (requires live credentials).
