# Project status

Last updated: 2026-12-21.

## Verification snapshot

| Check | Result |
|---|---|
| Offline suite | 1,643 passed, 1 skipped (optional `langchain_aws`), 100 subtests passed |
| New-module coverage (branch) | 88.51% (gate 85%) |
| New-module tests | 241 passed |
| Ruff (`src/`, `scripts/`) | clean |
| Bandit (`-ll`) | 0 medium/high findings |
| Dependency audit | no known vulnerabilities |
| Secret scan | clean |
| Requirements schema | 14 requirements valid |
| Post-SPCX fixes (live vendor checks) | Snapshot fallback via Twelve Data succeeded (`vendor fallback`, latest row 2026-12-23); derived SPCX fundamentals succeeded (quarterly run-rate basis, latest price $154.91); VWMA computed locally; Twelve Data 200-SMA warm-up verified on AAPL (275 points); SPCX has <200 trading days so 200-SMA is legitimately unavailable |
| Live end-to-end verification | 4 real DeepSeek runs; run3 via secure API `Overweight`, `guard_passed=true`, 11 calls / 119,636 tokens, audit valid; run4 with Alpha Vantage free key + SEC EDGAR (market+fundamentals) produced real OHLCV/indicators and 8 cards (post-fix gate check passes `Overweight` 2.5%); evidence `docs/evidence/live/` |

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
6. Yahoo Finance returned HTTP 429/403 from this network; market data works
   through **Twelve Data** (primary), **Eastmoney** (keyless fallback; endpoint
   intermittently resets from this network) or Alpha Vantage free daily fallback
   (run4). Yahoo verification snapshot now falls back to the configured market
   chain; `get_fundamentals` derives valuation ratios locally from SEC facts +
   latest close; Twelve Data indicator warm-up/VWMA/cache/retry are fixed.
   Alpha Vantage `NEWS_SENTIMENT` is premium on free plans, so the news analyst
   still needs Yahoo (proxy), or a paid key. SPCX listed in 2026, so indicators
   needing 200 trading days (200-SMA) cannot be computed yet.
7. Live verification is a 4-run smoke check, not a ten-run Before/After cost
   benchmark; the 8/8/3 defaults still lack a locally re-measured token delta.
