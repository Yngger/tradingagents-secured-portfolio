# AGENTS.md — project guide for contributors and coding agents

Read this first. It describes the repository layout, invariants and how work is
verified. Full process documentation: [`docs/process/sdlc.md`](docs/process/sdlc.md).

## What this is

A personal engineering edition built on the open-source TradingAgents baseline
(commit `9fa1196`, see `BASELINE.md`). Upstream supplies the multi-agent graph,
CLI, vendor routing and regression suite. Everything added on top — guardrails,
security controls, API, evaluation, tests, CI and docs — is maintained here.

## Layout

```
src/tradingagents/debate/       Osborn idea cards + structural convergence
src/tradingagents/telemetry/    per-call token metering callback
src/tradingagents/guardrails/  deterministic gate + graph node
src/tradingagents/security/    sanitize, redact, hash-chained audit
src/tradingagents/api/         hardened FastAPI service (optional [api] extra)
src/tradingagents/evaluation/  paper-portfolio simulator + metrics
src/tradingagents/graph/       LangGraph wiring (guardrail node is final)
test/offline/                  deterministic gate suite (no network, no keys)
test/live/                     integration tests (real keys, skipped by default)
docs/requirements/             14 requirements (FR/GRD/SEC/QA/OBS) + schema
docs/architecture/             architecture overview + ADRs 001–006
docs/security/                 threat model + security test report
docs/process/                  SDLC and traceability
docs/testing/                  test strategy and measured results
docs/evaluation/               methodology + synthetic results
docs/career/                   resume bullets and interview guide
scripts/                       validator, secret scan, dependency audit, evaluation
```

## Run and verify

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,api]"
pytest test/offline -q
ruff check src/ scripts/
python -m bandit -r src/tradingagents -ll -q
python scripts/dependency_audit.py
python scripts/secret_scan.py
python scripts/validate_requirements.py
```

## Invariants

- **Guardrails are deterministic and stdlib-only.** No LLM or third-party
  imports in `src/tradingagents/guardrails/`; only canonical tradeable ratings
  pass; everything else resolves to `REVIEW`; `REVIEW` is never tradeable.
- **Guardrail is the only path to `END`** from the Portfolio Manager
  (`Portfolio Manager → Guardrail Gate → END`). Do not add a bypass edge.
- **Position size is fail-closed**: missing, ambiguous, unparseable, leveraged,
  non-positive or over-cap sizes resolve to `REVIEW`.
- **Third-party vendor imports only in `src/tradingagents/dataflows/`**
  (`test/offline/test_layering.py` enforces the `yfinance` boundary).
- **No secrets in the repository, logs, errors, audit files or responses.**
  Redact on any new output path; API keys are kept only as hashes/fingerprints.
- **Security headers and uniform error shape apply to every API response**,
  including errors and middleware rejections.
- **`test/offline/` is the referee.** Never delete, skip or narrow a failing
  test to pass CI; update a fixture only when the contract deliberately changed
  and state why.
- **Structured debate is structural**: malformed idea cards are dropped, never
  invented; convergence requires non-empty stance signatures for both sides in
  two consecutive rounds.
- **Cost levers default to 8 / 8 / 3** (`max_tool_rounds`, `news_article_limit`,
  `global_news_queries`); changing them is a requirement change.
- **Every LLM call is metered**; keep aggregate usage equal to the sum of
  per-call records.
- Requirements `FR-01..04, GRD-01..03, SEC-01..04, QA-01..02, OBS-01` live in
  `docs/requirements/requirements.yaml`; read the fit criterion before coding.

## Working rules

1. Plan first: list files to change and why; keep changes focused.
2. Add or update offline tests with every behaviour change; security controls
   need negative tests.
3. Run the full offline suite plus lint, Bandit, dependency audit, secret scan
   and schema validation.
4. Never commit `.env`, real keys, personal data or transcripts.
5. Report commands run and observed results honestly.
6. Update docs when behaviour or contracts change.
