# TradingAgents — Guarded & Hardened Edition

[![CI](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-Apache%202.0-green)

A multi-agent stock-analysis system improved and hardened end to end: a
structured Osborn-style research debate with structural convergence, bounded
cost levers and per-call token metering, a deterministic guardrail gate in
front of LLM decisions, prompt-injection sanitisation for untrusted market text,
a secure HTTP API with authentication / rate limiting / tamper-evident audit,
and a reproducible offline evaluation harness.

> **Scope and authorship.** The third-party [TauricResearch/TradingAgents](https://github.com/TauricResearch/TradingAgents)
> baseline (commit `9fa1196`, Apache-2.0) is vendored unchanged in the first
> commit — it provides the multi-agent graph, CLI, vendor routing and regression
> suite. **Every change and addition on top of that baseline in this repository
> was designed and written by me** (see [`BASELINE.md`](BASELINE.md) for the
> baseline record): the guardrail package and graph wiring, security controls,
> HTTP API, paper-portfolio evaluator, tests, CI gates and all documentation.

---

## Highlights

| Area | What I built | Evidence |
|---|---|---|
| **Structured debate** | Bull/bear researchers follow Osborn's rules and emit idea cards (claim/evidence/stance/uncertainty); deterministic parser drops malformed cards; convergence is structural (both sides' non-empty stance signatures unchanged across consecutive rounds); Research Manager gets a card digest and records `termination_reason` / `convergence_rounds`. | `src/tradingagents/debate/`, researcher/manager changes, `test_structured_debate.py`, ADR 005 |
| **Cost control & metering** | Default levers `max_tool_rounds=8`, `news_article_limit=8`, three global news queries (env-overridable, invalid values fail loudly); per-call token metering callback with per-agent aggregation attached to graph runs, exposed in `final_state["usage"]` and API job results. | `default_config.py`, `src/tradingagents/telemetry/`, `test_cost_and_usage.py`, ADR 006 |
| **Decision guardrails** | Stdlib-only, zero-LLM deterministic gate: canonical rating check (5 tradeable tiers; `REVIEW` / out-of-enum / non-string vetoed), position-size parser with 10% cap and fail-closed ambiguity handling, trade-date validation. Wired as the final graph node `Portfolio Manager → Guardrail Gate → END`. | `src/tradingagents/guardrails/`, `test/offline/test_guardrails.py`, `docs/architecture/adr/001-guardrail-gate.md` |
| **Prompt-injection defense** | Untrusted news/global-news/insider text is NFKC-normalised, stripped of invisible/bidi characters, dangerous HTML and 13 instruction patterns neutralised, length-capped and data-delimited before reaching the model. Benign text stays byte-identical. | `security/sanitize.py`, wired in `agents/tools.py`, `test_security_sanitize.py` |
| **Secret handling & audit** | Pattern + sensitive-key redaction before any log/audit/error write; append-only SHA-256 hash-chained audit log (`0600`, `flock`, `fsync`), `/readyz` fails on tamper. | `security/redact.py`, `security/audit.py`, `test_security_redact.py`, `test_security_audit.py` |
| **Secure API** | FastAPI service (`[api]` extra): hashed constant-time API keys, per-key sliding-window rate limit, pending-job cap, declared + chunked body-size caps, strict validation (path-traversal ticker rejection), owner-scoped jobs with idempotency, security headers on every response, sandboxed report CSP, uniform errors. | `src/tradingagents/api/`, `test_api_security.py`, `docs/architecture/adr/002-secure-api-boundary.md` |
| **SAST & supply-chain loop** | Triaged 5 Bandit medium findings: switched external XML parsing to `defusedxml`, enforced HTTPS in vendor openers, replaced string-built SQL, reworded one false-positive prompt; added pip-audit annotation wrapper, secret scanner, and fixed 4 dependency findings (soupsieve CVEs + runner setuptools). | `docs/security/security-test-report.md` |
| **Offline evaluation** | Deterministic paper-portfolio simulator: decisions execute at the next bar open (no lookahead), 10% cap, 5 bps costs, `REVIEW` never traded, metrics for return/CAGR/volatility/Sharpe/drawdown/turnover/hit-rate/benchmark. | `evaluation/paper.py`, `docs/evaluation/`, `test_evaluation_paper.py` |
| **Verification** | **1,643 offline tests passed** (1 skipped optional extra), **241 tests** for the new modules, **88.39% branch coverage** on those modules (gate 85%), 4 CI jobs: Schema, Offline, Static, Security. | `.github/workflows/ci.yml`, `docs/testing/test-strategy.md` |

---

## Architecture

```mermaid
flowchart LR
    subgraph Clients
        CLI[CLI / Python]
        HTTP[API client]
    end
    HTTP -->|X-API-Key, rate-limited| API[FastAPI service]
    API -->|background job| G[TradingAgents graph]
    CLI --> G
    G -->|tool calls| T[Analyst tools]
    T -->|sanitised external text| S[security.sanitize]
    T -->|HTTPS / defused XML| V[Market, news, social, filing vendors]
    G --> PM[Portfolio Manager<br/>proposal]
    PM --> DG[Guardrail Gate<br/>GRD-01 rating · GRD-02 sizing · GRD-03 date]
    DG -->|tradeable| OUT[Reports · memory log · API result]
    DG -->|vetoed| REV[REVIEW]
    G --> U2[telemetry: per-call usage -> final_state usage]
    API --> A[(hash-chained audit.jsonl)]
    API --> M[/metrics/]
    PP[Paper-portfolio evaluator] --> R[Evaluation report]
```

- System design: [`docs/architecture/architecture.md`](docs/architecture/architecture.md)
- Decision records: ADRs [001](docs/architecture/adr/001-guardrail-gate.md) (guardrail gate), [002](docs/architecture/adr/002-secure-api-boundary.md) (API boundary), [003](docs/architecture/adr/003-audit-and-redaction.md) (audit & redaction), [004](docs/architecture/adr/004-paper-portfolio-evaluation.md) (evaluation), [005](docs/architecture/adr/005-structured-debate.md) (structured debate), [006](docs/architecture/adr/006-cost-levers-and-token-metering.md) (cost & metering)
- Threat model: [`docs/security/threat-model.md`](docs/security/threat-model.md)

---

## Quick start

Requires Python ≥ 3.11.

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,api]"          # core + tests + linters + API extra
cp .env.example .env                 # provider keys only when running real analyses

pytest test/offline -q               # offline gate: no network, no keys
```

### Run the secure API (demo mode, no LLM/vendor calls)

```sh
export TRADINGAGENTS_API_KEYS="$(python -c 'import secrets; print(secrets.token_urlsafe(24))')"
export TRADINGAGENTS_AUDIT_LOG_PATH="./audit.jsonl"
tradingagents-api --demo --port 8000
```

```sh
KEY="$TRADINGAGENTS_API_KEYS"
curl -s http://127.0.0.1:8000/healthz

curl -s -X POST http://127.0.0.1:8000/api/v1/analyses \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -H "Idempotency-Key: demo-1" \
  -d '{"ticker":"NVDA","trade_date":"2026-11-19","analysts":["market","news"]}'

curl -s http://127.0.0.1:8000/api/v1/analyses/<job-id> -H "X-API-Key: $KEY"
curl -s http://127.0.0.1:8000/api/v1/analyses/<job-id>/report -H "X-API-Key: $KEY"
curl -s http://127.0.0.1:8000/metrics -H "X-API-Key: $KEY"
```

Without `--demo`, the service runs the real `TradingAgentsGraph` (needs provider
keys and vendor network access). Settings are documented in `.env.example` and
`api/config.py`.

### CLI

```sh
tradingagents                        # interactive multi-agent analysis
```

### Reproducible evaluation

```sh
python scripts/run_evaluation.py --demo --bars 252 --seed 42
```

Latest synthetic demo (`docs/evaluation/results/`): 252 bars, 41 trades,
2 `REVIEW` decisions blocked, Sharpe 1.34, max drawdown 0.72%, total return
+1.76% vs buy-and-hold +47.94% (a 10% position cap leaves most capital in cash —
the synthetic demo validates the simulator and is **not** evidence of LLM alpha).
Real runs use `--prices prices.csv --decisions decisions.json`.

---

## Security posture

| Control | Implementation |
|---|---|
| Structured debate (FR-01..02) | `debate/cards.py`; researcher/manager nodes; structural convergence requires non-empty signatures | 
| Cost & metering (FR-03..04) | `default_config.py` 8/8/3 levers + env validation; `telemetry/usage.py` callback; `final_state["usage"]` and API result |
| Guardrails (GRD-01..03) | `guardrails/gate.py` + `guardrails/node.py`; final graph node; stdlib-only; fail-closed |
| Input sanitisation (SEC-01) | `security/sanitize.py`, wired at news / global-news / insider tool boundaries |
| Secret redaction (SEC-02) | `security/redact.py`; audit and error paths never echo raw keys or token-shaped strings |
| Tamper-evident audit (SEC-02) | `security/audit.py`; JSONL SHA-256 chain, `0600`, `flock`; `/readyz` verifies |
| API hardening (SEC-03) | `api/app.py`, `api/config.py`, `api/store.py`, `api/schemas.py`; OWASP API Top 10 mapping in report |
| Scanner hardening (SEC-04) | HTTPS-only vendor URLs, `defusedxml` for feeds, literal SQL; Bandit medium+ = 0, pip-audit clean, secret scan clean |
| Reproducible QA (QA-01) | Network blocked for all non-integration tests; new-module branch coverage gate ≥ 85% |
| Paper evaluation (QA-02) | `evaluation/paper.py` — no lookahead, costs, cap, `REVIEW` blocked |
| Observability (OBS-01) | Request IDs, Prometheus-style `/metrics`, readiness audit check |

Reports: [`docs/security/security-test-report.md`](docs/security/security-test-report.md) ·
[`docs/testing/test-strategy.md`](docs/testing/test-strategy.md) ·
[`docs/process/sdlc.md`](docs/process/sdlc.md)

---

## Data sources and keys

| Data | Vendor | Key | Notes |
|---|---|---|---|
| Prices & indicators | Twelve Data | `TWELVE_DATA_API_KEY` | Free ~800 req/day, ~8/min; primary recommendation |
| Prices & indicators | Eastmoney | none | Keyless fallback for US stocks/ETFs; local indicators; availability varies |
| Prices & indicators | Alpha Vantage | `ALPHA_VANTAGE_API_KEY` | Free ~25 req/day; free daily-series fallback implemented; news endpoint premium |
| Prices & indicators | Yahoo Finance | none | IP rate-limited (429/403) from this network |
| Company filings/fundamentals | SEC EDGAR | none | Point-in-time statements; used first in `fundamental_data`; US companies only |
| Macro | FRED | `FRED_API_KEY` | Free key: <https://fredaccount.stlouisfed.org/apikeys>; set in `.env` |
| Prediction markets | Polymarket | none | Current odds only |

For a US stock (for example `AAPL`, `KO`, `TSLA`) use analysts
`market,fundamentals`: market data comes from Twelve Data → Eastmoney, while
fundamentals come from SEC EDGAR statements. For an ETF such as `SPY`, use
`market` (corporate statements do not exist for an ETF trust) or add an
ETF/index data source. News still needs Yahoo (proxy) or a paid news vendor.

## Live verification (real DeepSeek API + SEC EDGAR)

Three real end-to-end runs were executed on `NVDA / 2026-11-19` with
`deepseek-flash` (temperature 0.0, max 4096 output tokens), using the
fundamentals analyst and real SEC EDGAR filings. Yahoo Finance was rate-limited
(HTTP 429) from this network, so price/news tools degraded to explicit
`DATA_UNAVAILABLE`; the LLM pipeline, SEC data path, guardrail, usage meter,
secure API, report and audit chain were exercised for real.

| Run | Entry | Result | Usage |
|---|---|---|---|
| run1 | `scripts/live_verify.py` (direct graph) | 8 Osborn cards (4 bull / 4 bear), debate `max_rounds`; guardrail `REVIEW` (real summary raised `sizing_ambiguous`) → parser fixed | 10 calls · 109,288 tokens · 217 s |
| run2 | secure API job | succeeded, per-agent usage captured; guardrail `REVIEW` from quoted `"allocation"` false match → regex fixed | 11 calls · 110,699 tokens |
| run3 | secure API job | succeeded, **published `Overweight`, `guard_passed=true`**, report under `sandbox` CSP, no-key `/metrics` → 401, audit chain valid | 11 calls · **119,636 tokens** |
| run4 | direct graph, `market,fundamentals` via Alpha Vantage free key + SEC EDGAR | real OHLCV/indicators + filings; 8 cards; post-fix offline gate check passes `Overweight` 2.5% | 19 calls · 233,503 tokens · 413 s |

### If Yahoo Finance returns HTTP 429/403

Yahoo rate-limits shared egress IPs (common from WSL/cloud/NAT). The project has
three ways around it:

1. **Switch vendors (recommended)** — set an Alpha Vantage key and route price,
   indicator and news categories there; no code change needed:

   ```sh
   export ALPHA_VANTAGE_API_KEY="..."
   export TRADINGAGENTS_CORE_STOCK_APIS=alpha_vantage
   export TRADINGAGENTS_TECHNICAL_INDICATORS=alpha_vantage
   # keep point-in-time filings on SEC EDGAR first:
   export TRADINGAGENTS_FUNDAMENTAL_DATA=sec_edgar,alpha_vantage
   ```

   **Twelve Data (recommended primary)** — free key from
   <https://twelvedata.com/pricing>; ~800 requests/day, ~8/min; supports US
   stocks/ETFs and the indicators the analysts ask for:

   ```sh
   export TWELVE_DATA_API_KEY="..."
   export TRADINGAGENTS_CORE_STOCK_APIS=twelve_data,eastmoney
   export TRADINGAGENTS_TECHNICAL_INDICATORS=twelve_data,eastmoney
   export TRADINGAGENTS_FUNDAMENTAL_DATA=sec_edgar,alpha_vantage
   ```

   **Eastmoney (keyless fallback)** — no API key, US stocks/ETFs:
   `eastmoney` resolves symbols through its public search endpoint and computes
   indicators locally from daily bars (plain HTTP API; availability can be
   intermittent from some networks, Twelve Data is the primary source).
   **Resilience details**: indicator requests use a 400-day warm-up so 200-day
   averages work when the symbol has enough history; VWMA is computed locally;
   MACD variants share one cached request; rate limits retry with backoff. When
   Yahoo's verification snapshot is unavailable, the tool falls back to the
   configured market-data chain (Twelve Data/Eastmoney) and labels the output as
   a vendor fallback. `get_fundamentals` derives P/E, P/S, P/B, EV/Sales, FCF
   yield and earnings yield locally from SEC facts + latest close (latest annual,
   or latest quarter annualized ×4 run-rate for newly listed companies, never
   labelled TTM).
   **Alpha Vantage** also works: the adapter falls back from premium
   `TIME_SERIES_DAILY_ADJUSTED` to free `TIME_SERIES_DAILY`; `NEWS_SENTIMENT`
   is premium, and free checks are limited to ~25 requests/day.
   `TRADINGAGENTS_MACRO_DATA` (FRED, free key from
   <https://fredaccount.stlouisfed.org/apikeys>) and
   `TRADINGAGENTS_PREDICTION_MARKETS` are also overridable.
2. **Use a proxy/VPN** — if a proxy is available (e.g. Clash on the Windows host
   reachable from WSL), export `HTTPS_PROXY`/`HTTP_PROXY` pointing at it, then
   verify with `curl -I "https://query1.finance.yahoo.com/v8/finance/chart/NVDA?range=5d&interval=1d"`.
   Yahoo's 429 is IP-based, so changing the egress IP is the direct fix.
3. **Wait / reuse cache** — the block usually lifts after a cool-down; the
   project caches OHLCV under `TRADINGAGENTS_CACHE_DIR` (default
   `~/.tradingagents/cache`), so repeated runs don't re-fetch the same range.
   `scripts/live_verify.py` uses a temporary cache by default; set
   `TRADINGAGENTS_CACHE_DIR` or use the API service for persistent caching.

The live smoke run used option 4 — the fundamentals analyst with real SEC EDGAR
filings — which needs no Yahoo access.

Evidence: `docs/evidence/live/{run1_initial,run2_api,run3_api,run4_alpha}/` and
`docs/testing/test-strategy.md` §6. Both parser bugs found by real runs now have
offline regression tests (`test_guardrails.py`, 74 tests). This is a live smoke
verification; the ten-run Before/After cost benchmark has **not** been re-run.

---

## Repository map

```
src/tradingagents/
  debate/          Osborn idea cards + structural convergence           ← my code
  telemetry/       per-call token metering callback                     ← my code
  guardrails/      deterministic gate + graph node                      ← my code
  security/        sanitize · redact · hash-chained audit               ← my code
  api/             hardened FastAPI service (optional [api] extra)      ← my code
  evaluation/      paper-portfolio simulator + metrics                  ← my code
  graph/           LangGraph wiring (guardrail node added at the end)
  agents/          upstream agents + sanitisation and prompt hooks
  dataflows/       vendor routing; HTTPS/XXE hardening applied
  memory/          decision log, reflection, settlement
src/cli/           "tradingagents" CLI (upstream)
test/offline/      1,643 deterministic tests (upstream 1,399 + 244 new)
test/live/         integration tests (real key, skipped by default)
docs/requirements/ 14 requirements (FR/GRD/SEC/QA/OBS) + JSON schema
docs/architecture/ architecture overview + ADR 001–006
docs/security/     threat model + security test report
docs/process/      SDLC and traceability
docs/testing/      test strategy and measured results
docs/evaluation/   methodology + reproducible synthetic results
docs/career/       resume bullets (EN/CN) and interview guide
scripts/           requirement validator, secret scan, dependency audit, evaluation runner
```

---

## Tests and CI

```sh
pytest test/offline -q                 # full offline gate
ruff check src/ scripts/               # static analysis
python -m bandit -r src/tradingagents -ll -q
python scripts/dependency_audit.py     # pip-audit with CI annotations
python scripts/secret_scan.py
python scripts/validate_requirements.py
```

GitHub Actions runs four jobs on every push/PR to `main`:
**Schema Gate**, **Offline Test Gate**, **Static Analysis Gate**, and
**Security Gate** (Bandit, pip-audit, secret scan, guardrails/security/API/evaluation
coverage ≥ 85%).

---

## Attribution and license

Upstream baseline: [TauricResearch/TradingAgents](https://github.com/TauricResearch/TradingAgents)
at commit `9fa1196fffbcfd9de5146d2dd2869df84ab99838` (see `BASELINE.md`).
Licensed under the Apache License 2.0 (`LICENSE`), inherited from upstream.
This is an engineering project, not investment advice.
