# Test strategy

## 1. Tiers

| Tier | Purpose | Where | Examples |
|---|---|---|---|
| Unit | Deterministic rules, edge cases, fail-closed behaviour | `test_structured_debate.py`, `test_cost_and_usage.py`, `test_guardrails.py`, `test_security_*.py`, `test_evaluation_paper.py` | idea-card parser; convergence; token metering; REVIEW never traded; hash chain tamper |
| Contract / component | HTTP API via in-process client; job lifecycle; headers; tenant isolation | `test_api_security.py` | 401/404/409/413/422/429, CSP sandbox, audit events |
| Integration (offline) | Full graph with scripted models, mocked vendor transports, report rendering | upstream `test/offline/` suite | end-to-end run reaches `Overweight` through the guardrail gate |
| Live (not a gate) | Real DeepSeek key and network | `test/live/` (`-m integration`) | reasoning smoke test |
| Evaluation | Portfolio simulation on synthetic and exported data | `test_evaluation_paper.py`, `scripts/run_evaluation.py` | next-open execution, costs, metrics |

Network is blocked for every non-integration test by `test/conftest.py`
(sockets, DNS and yfinance's libcurl session), so the gate needs no credentials.

## 2. How to run

```sh
# full deterministic gate
pytest test/offline -q

# new modules with coverage gate (CI security job)
pytest test/offline/test_structured_debate.py \
       test/offline/test_cost_and_usage.py \
       test/offline/test_guardrails.py \
       test/offline/test_security_sanitize.py \
       test/offline/test_security_redact.py \
       test/offline/test_security_audit.py \
       test/offline/test_security_dataflows.py \
       test/offline/test_api_security.py \
       test/offline/test_evaluation_paper.py \
       --cov=tradingagents.debate --cov=tradingagents.telemetry \
       --cov=tradingagents.guardrails --cov=tradingagents.security \
       --cov=tradingagents.api --cov=tradingagents.evaluation \
       --cov-branch --cov-fail-under=85 -q

# live test (real key, skipped by default)
pytest test/live -m integration
```

API tests are skipped automatically if the optional `[api]` extra is not
installed (`pytest.importorskip`); CI installs `.[dev,api]`.

## 3. Latest local results

Environment: Linux, Python 3.14.4, FastAPI 0.168.3, pytest 9.2.0.

| Check | Result |
|---|---|
| `pytest test/offline -q` | **1,623 passed, 1 skipped** (optional `langchain_aws`), 100 subtests passed, ~25 s |
| New-module subset + branch coverage | **221 passed, 90.25%** combined coverage (gate 85%); plus 3 new Alpha Vantage fallback tests in the existing vendor suite → **224 new tests** |
| `ruff check src/ scripts/` | All checks passed |
| `bandit -r src/tradingagents -ll -q` | 0 medium+ findings (2 justified `nosec B310`) |
| `python scripts/dependency_audit.py` | OK, no known vulnerabilities |
| `scripts/secret_scan.py` | OK, no credentials |
| Requirements schema | 14 requirements valid |

Test composition of the 224 new tests: structured debate 19, cost/usage 15,
guardrails 76, sanitisation 27, redaction 16, audit 10, dataflows hardening 10,
API 22, evaluation 13.

## 4. Test design rules

1. **Test the boundary the requirement names.** Sanitisation tests include the
   tool-boundary helper; API tests go through HTTP rather than calling handlers.
2. **Negative tests are the feature.** Security tests assert what must *not*
   happen: 401 without key, 404 for another tenant's job, 413 for oversized
   bodies, `REVIEW` never traded, secrets absent from files and responses.
3. **Assert the honest value.** Upstream tests were not weakened; the end-to-end
   fixture was updated to state a position size because the new GRD-02 contract
   deliberately rejects decisions without one.
4. **Keep tests independent and deterministic.** Each API test creates its own
   temporary audit path, injects its own runner and shuts the executor down via
   `TestClient` context management.

## 5. Coverage policy

- CI enforces **≥ 85% branch coverage** on the new modules; current total is
  **90.25%**.
- `api/runner.py`'s real `GraphRunner` is a thin wrapper over the full graph and
  is not unit-tested offline (needs provider credentials); its contract is
  covered via injected runners.

## 6. Live end-to-end verification (2026-12-21)

Real provider calls were run with `deepseek-flash` (temperature 0.0, max 4096
output tokens) on `NVDA / 2026-11-19` using the fundamentals analyst and real
SEC EDGAR filings. Yahoo Finance returned HTTP 429 (rate limited) from this
network, so price/news tools degraded to explicit `DATA_UNAVAILABLE`; the
fundamentals path and the full LLM pipeline were exercised end to end.

| Run | Entry point | Result | Usage |
|---|---|---|---|
| run1 (initial) | `scripts/live_verify.py` (direct graph) | debate: 8 Osborn cards, `max_rounds`; guardrail vetoed to `REVIEW` due `sizing_ambiguous` (real prose had 5% suggested size plus 10% hard cap / 2-3% scenario weights) | 10 calls, 109,288 tokens, 217 s |
| run2 | secure API `POST /api/v1/analyses` | job succeeded, usage attributed to 9 agents; guardrail vetoed because the word `"allocation"` in a quoted sentence matched the explicit-size regex with a distant 25% | 11 calls, 110,699 tokens |
| run3 | secure API `POST /api/v1/analyses` | job succeeded, **published `Overweight`, `guard_passed=true`** (5% suggested size), report served with `sandbox` CSP, `/metrics` without key → 401, audit chain valid (5 entries) | 11 calls, 76,713 input / 42,923 output = **119,636 tokens** |
| run4 | `scripts/live_verify.py` with Alpha Vantage free key + SEC EDGAR, analysts `market,fundamentals` | real price/indicator data + filings; 8 Osborn cards; second portfolio summary had decimal `2.5%` label → parser fixed; offline re-evaluation of captured decision passes `Overweight` 2.5% | 19 calls, 173,697 input / 59,806 output = **233,503 tokens**, 413 s |

Secrets are never written to evidence; artifacts are under
`docs/evidence/live/{run1_initial,run2_api,run3_api,run4_alpha}/`. Parser defects
found by real runs (hard-cap/scenario weights, quoted "allocation", and decimal
`2.5%` split at the dot) were fixed and covered by offline regression tests
(`test_guardrails.py`). Yahoo 429/403 was worked around with Alpha Vantage:
its `TIME_SERIES_DAILY_ADJUSTED` is premium, so `alpha_vantage/stock.py` now
falls back to the free `TIME_SERIES_DAILY` endpoint; `NEWS_SENTIMENT` remains
premium on the free plan. This is a smoke/verification batch, not the ten-run
Before/After cost benchmark.
