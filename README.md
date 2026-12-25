# TradingAgents — extended edition

[![CI](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-Apache%202.0-green)

This is my extended version of [TauricResearch/TradingAgents](https://github.com/TauricResearch/TradingAgents).
Upstream is vendored unchanged in the first commit of this repo. Everything on
top of it is mine: a structured bull/bear debate, cost limits and token usage
tracking, a deterministic check before a decision is published, input
sanitisation and an audit log, a small FastAPI service, and a paper-portfolio
evaluator. I also added an offline test suite for all of it and wired it into CI.

It is still a research/engineering project, not trading software. Nothing here
is investment advice.

---

## What I changed, and why

Upstream already gives you the whole multi-agent pipeline (analysts → research
debate → trader → risk debate → portfolio manager). My changes are mostly about
making that pipeline easier to trust, cheaper to run and easier to inspect:

- **Structured debate.** The bull and bear now write short "idea cards"
  (`claim`, `evidence`, `stance`, `uncertainty`) under Osborn's brainstorming
  rules, followed by their normal argument. A small parser checks the cards and
  drops anything malformed. The debate can stop early when both sides stop
  changing their stance signatures; otherwise it stops at the round cap. The
  reason (`converged` or `max_rounds`) is recorded in state.
- **Cost limits and token metering.** Defaults are now 8 tool rounds, 8 ticker
  articles and 3 global news queries (overridable by env vars; invalid values
  fail loudly). Every LLM call is metered by a callback, grouped by agent, and
  attached to the final state and API result as `usage`.
- **A guardrail before publication.** The portfolio manager's output is only a
  proposal. A stdlib-only node checks the rating (five canonical tiers;
  `REVIEW`/unknown/missing fails closed), the stated position size (one
  percentage, max 10%, no leverage/ambiguity) and the trade date. Any failure
  publishes `REVIEW`. It sits between the portfolio manager and `END`.
- **Untrusted text stays untrusted.** News, global-news and insider text is
  normalised, stripped of invisible characters, dangerous HTML and known
  instruction patterns before it reaches the model. Normal text is left
  unchanged.
- **Smaller secrets/audit surface.** Logs, errors and audit events go through
  redaction. Audit lines form a SHA-256 hash chain; `/readyz` verifies it.
- **A safer HTTP API.** The same graph can be run through a FastAPI service
  with hashed API keys, per-key rate limits, request-size limits, strict input
  validation, owner-scoped jobs, idempotency keys, security headers and a
  sandboxed report page.
- **A way to score a rating sequence.** `evaluation/paper.py` simulates a small
  long-only book: decisions fill at the next bar's open (no lookahead), costs
  are charged, `REVIEW` is never traded, and it reports return, drawdown,
  Sharpe, turnover and hit rate against buy-and-hold.

I wrote everything above from scratch. The only upstream files I edited are the
hooks needed to wire it in; they are listed in [`BASELINE.md`](BASELINE.md).

---

## Quick start

Needs Python 3.11+.

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,api]"
cp .env.example .env          # add keys only when you want real analyses

pytest test/offline -q        # no network, no keys needed
```

### CLI

```sh
tradingagents
```

Or pass everything on the command line:

```sh
python3 -m cli.main \
  --ticker NVDA --date 2026-12-23 \
  --analysts market,fundamentals \
  --save --show --html
```

Reports are written under `~/.tradingagents/logs/<TICKER>/<date>/reports/`
during a run; the complete report and HTML page are saved to the path printed
at the end (`✓ Report saved to: ...`).

### API (demo mode, no LLM calls)

```sh
export TRADINGAGENTS_API_KEYS="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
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

Without `--demo` it runs the real graph, so you need a model key and a working
data vendor. `/healthz` and `/readyz` are public; everything else needs
`X-API-Key`. In production mode `/docs` and `/openapi.json` are disabled and
HSTS is added.

### Paper-portfolio evaluator

```sh
python scripts/run_evaluation.py --demo --bars 252 --seed 42
```

The synthetic demo (252 bars, 41 trades, 2 `REVIEW` blocked) produces Sharpe
1.34, max drawdown 0.72% and +1.76% return vs +47.94% for buy-and-hold. That
underperformance is mostly the 10% position cap leaving cash idle in a rising
synthetic market. It checks the simulator, not the model's alpha. For real
data use `--prices prices.csv --decisions decisions.json`.

---

## Data sources and keys

Yahoo Finance rate-limited this machine's IP (429/403), so I added two more
market-data routes and made the snapshot tool fall back when Yahoo is
unavailable.

| Data | Vendor | Key | Notes |
|---|---|---|---|
| Prices & indicators | Twelve Data | `TWELVE_DATA_API_KEY` | Free plan ~800 req/day, ~8/min; primary source |
| Prices & indicators | Eastmoney | none | Keyless US stock/ETF fallback; indicator values computed locally; endpoint availability varies |
| Prices & indicators | Alpha Vantage | `ALPHA_VANTAGE_API_KEY` | Free plan ~25 req/day; free daily-series fallback; news endpoint is premium |
| Prices & indicators | Yahoo Finance | none | Blocked from my network, works through your own proxy/VPN |
| Company filings | SEC EDGAR | none (set `SEC_EDGAR_USER_AGENT`) | Point-in-time statements; US filers only |
| Valuations | derived locally | none | SEC annual facts (or latest quarter ×4 run-rate for new listings) + latest close |
| Macro | FRED | `FRED_API_KEY` | Free key: <https://fredaccount.stlouisfed.org/apikeys> |
| Prediction markets | Polymarket | none | Current odds only |

Suggested `.env`:

```sh
TWELVE_DATA_API_KEY=...
TRADINGAGENTS_LLM_PROVIDER=deepseek
TRADINGAGENTS_QUICK_THINK_LLM=deepseek-flash
TRADINGAGENTS_DEEP_THINK_LLM=deepseek-flash
TRADINGAGENTS_TEMPERATURE=0.0
TRADINGAGENTS_MAX_TOKENS=4096
TRADINGAGENTS_CORE_STOCK_APIS=twelve_data,eastmoney
TRADINGAGENTS_TECHNICAL_INDICATORS=twelve_data,eastmoney
TRADINGAGENTS_FUNDAMENTAL_DATA=sec_edgar,alpha_vantage
```

Vendor chains are tried in the order written. If Twelve Data is missing or
rate-limited, the router tries Eastmoney; if SEC EDGAR cannot serve a company
profile, the local derived-fundamentals adapter handles the valuation ratios
before Alpha Vantage is ever needed.

A few implementation details worth knowing:

- Twelve Data indicator requests use a fixed 400-day warm-up, so 200-day averages
  work when the symbol has enough history (SPCX, listed June 2026, does not yet).
- VWMA is computed locally from close/volume. `macd`/`macds`/`macdh` share one
  cached response, and rate limits retry with backoff.
- When Yahoo's verification snapshot fails, it is rebuilt from the configured
  market chain and labelled `(vendor fallback)`.
- Fundamentals ratios (P/E, P/S, P/B, EV/Sales, FCF yield, earnings yield) are
  derived from SEC facts + the latest close. Annual data is preferred; if a
  newly listed company has only 10-Qs, the latest quarter is annualised ×4 and
  marked as run-rate, never as TTM.

For a US stock use `--analysts market,fundamentals`. For an ETF like `SPY` use
`--analysts market` only — an ETF trust has no corporate statements. News and
insider data still need Yahoo (proxy) or a paid vendor.

### Avoiding a Yahoo 429

If you have a proxy or VPN, point WSL at it before running:

```sh
HOST_IP=$(ip route show default | awk '{print $3}')
export HTTPS_PROXY="http://$HOST_IP:7890"
export HTTP_PROXY="$HTTPS_PROXY"
export ALL_PROXY="$HTTPS_PROXY"
export NO_PROXY="localhost,127.0.0.1"
curl -I "https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=5d&interval=1d"
```

Enable "Allow LAN" (and the firewall rule) on the Windows proxy. If the curl
test returns 200, set `TRADINGAGENTS_NEWS_DATA=yfinance` and Yahoo snapshot/news
come back automatically. Otherwise leave the Twelve Data/Eastmoney/SEC setup
as is; it does not depend on Yahoo.

---

## What I actually ran

Real DeepSeek runs used `deepseek-flash`, temperature 0.0, max 4096 output
tokens. Yahoo was unavailable on this network, so the first three runs used the
fundamentals analyst with SEC EDGAR; the fourth used Alpha Vantage free daily
data + SEC EDGAR.

| Run | Entry point | Result | Usage |
|---|---|---|---|
| run1 | `scripts/live_verify.py`, direct graph | 8 idea cards; guardrail blocked to `REVIEW` because the summary mixed a 5% size with a 10% cap / 2-3% scenario weights → parser fixed | 10 calls, 109,288 tokens, 217 s |
| run2 | secure API job | succeeded; guardrail blocked because quoted `"allocation"` near `25%` matched the explicit-size regex → regex fixed | 11 calls, 110,699 tokens |
| run3 | secure API job | succeeded, published `Overweight` with `guard_passed=true`; sandbox CSP on report; no-key `/metrics` → 401; audit chain valid | 11 calls, 119,636 tokens |
| run4 | direct graph, Alpha Vantage + SEC EDGAR, `market,fundamentals` | 8 cards, real OHLCV/indicators + filings; decimal `2.5%` size exposed a dot-splitting bug → fixed and re-checked | 19 calls, 233,503 tokens, 413 s |

A later SPCX run (`2026-12-24`) exposed the data problems that led to the vendor
fixes above: Yahoo snapshot failed, Alpha profile/valuation was premium, and
Twelve Data's 200-SMA request was too short; Bollinger/VWMA calls were hit by
the 8/min burst limit while Eastmoney was resetting connections. After the
fixes, live vendor checks succeeded for the snapshot fallback, derived SPCX
fundamentals, VWMA, and AAPL's 200-SMA. SPCX's 200-SMA remains unavailable until
it has ~200 trading days of history, which the report now states plainly.

Evidence is under `docs/evidence/live/`. These are smoke/verification runs, not
a ten-run Before/After cost benchmark; I don't claim a measured token reduction
for the 8/8/3 defaults.

---

## Known limits

- News and insider transactions still need Yahoo (proxy) or a paid vendor; with
  the free setup they degrade to `DATA_UNAVAILABLE` and the report says so.
- SPCX does not have 200 trading days yet, so 200-day indicators are unavailable.
- Rate limits, job state and the job store are in-process. Multi-replica use
  would need a shared store/limiter.
- The audit chain detects edits/deletes/reorders, but has no external anchor.
- Prompt-injection detection is pattern-based; the guardrail is the last line
  of defence for decision integrity.
- The synthetic evaluation is not evidence of alpha.

---

## Repository map

```
src/tradingagents/
  debate/          idea cards + structural convergence
  telemetry/       per-call token meter
  guardrails/      deterministic gate + graph node
  security/        sanitise, redact, hash-chained audit
  api/             FastAPI service (optional [api] extra)
  evaluation/      paper-portfolio simulator
  dataflows/       vendor routing + Twelve Data/Eastmoney/derived fundamentals
  graph/ agents/   upstream pipeline with my hooks
src/cli/           upstream CLI
test/offline/      1,643 tests (1,399 upstream + 244 added)
docs/              requirements, architecture/ADRs, security, testing, evaluation
scripts/           validators, secret scan, dependency audit, live run, evaluation
```

## Tests and CI

```sh
pytest test/offline -q
ruff check src/ scripts/
python -m bandit -r src/tradingagents -ll -q
python scripts/dependency_audit.py
python scripts/secret_scan.py
python scripts/validate_requirements.py
```

Current state: **1,643 passed, 1 skipped**; 241 new-module tests at **88.51%**
branch coverage; Bandit medium+ = 0; pip-audit clean; secret scan clean.
GitHub Actions runs four jobs: Schema, Offline Test, Static Analysis and
Security (Bandit + pip-audit + secret scan + coverage gate).

## Credits

Upstream baseline: [TauricResearch/TradingAgents](https://github.com/TauricResearch/TradingAgents)
at commit `9fa1196fffbcfd9de5146d2dd2869df84ab99838` (Apache-2.0; see
[`BASELINE.md`](BASELINE.md)). Licensed under Apache-2.0 (`LICENSE`).
