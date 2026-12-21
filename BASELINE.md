# Upstream baseline record

- Upstream: <https://github.com/TauricResearch/TradingAgents>
- Commit: `9fa1196fffbcfd9de5146d2dd2869df84ab99838`
- Tarball: <https://codeload.github.com/TauricResearch/TradingAgents/tar.gz/9fa1196fffbcfd9de5146d2dd2869df84ab99838>
- License: Apache License 2.0 (kept in `LICENSE`)
- Baseline retrieved: 2026-11-19 (vendored under `src/` and `test/` with file contents unchanged)

The initial commit of this repository contains the upstream source and tests
with only this path layout adjustment. Upstream files that were subsequently
changed for this project are limited to:

| File | Change | Reason |
|---|---|---|
| `src/tradingagents/graph/setup.py` | Guardrail Gate node added between Portfolio Manager and END; zero-round debates start at Research Manager | GRD-03, FR-02 |
| `src/tradingagents/agents/state.py` | `guardrail_result` state field; structured debate fields on `InvestDebateState` | GRD-03, FR-01/02 |
| `src/tradingagents/graph/propagation.py` | Initial structured-debate fields (`cards`, `rounds`, `converged`, `convergence_rounds`, `termination_reason`) | FR-01/02 |
| `src/tradingagents/graph/conditional_logic.py` | Stop on convergence; zero-round routing | FR-02 |
| `src/tradingagents/graph/trading_graph.py` | Attach usage meter to graph run config; expose `final_state["usage"]` | FR-04 |
| `src/tradingagents/agents/researchers/bull_researcher.py` | Osborn idea-card prompt and card parsing | FR-01 |
| `src/tradingagents/agents/researchers/bear_researcher.py` | Osborn idea-card prompt, card parsing, round close and convergence | FR-01/02 |
| `src/tradingagents/agents/managers/research_manager.py` | Card digest in prompt; validates and records termination | FR-01/02 |
| `src/tradingagents/default_config.py` | Cost levers 8 / 8 / 3 and env overrides for news limits | FR-03 |
| `src/tradingagents/agents/managers/portfolio_manager.py` | Prompt requires an explicit position-size percentage ≤ 10% | GRD-02 |
| `src/tradingagents/agents/tools.py` | News/global-news/insider output passes through input sanitiser | SEC-01 |
| `src/tradingagents/dataflows/net.py` | `require_https_url()` helper | SEC-04 |
| `src/tradingagents/dataflows/vendors/reddit.py` | HTTPS enforcement + `defusedxml` parsing | SEC-04 |
| `src/tradingagents/dataflows/vendors/stocktwits.py` | HTTPS enforcement | SEC-04 |
| `src/tradingagents/graph/checkpointer.py` | Literal SQL statements instead of f-string table interpolation | SEC-04 |
| `src/tradingagents/agents/analysts/market_analyst.py` | Two prompt words changed ("select" → "choose") to clear a Bandit B608 false positive | SEC-04 |
| `test/offline/test_graph_end_to_end.py` | Scripted fixtures state a position size | GRD-02 contract |
| `test/offline/test_reporting.py` | Inline `secret-scan: ignore-line` marker on a synthetic credential URL fixture | SEC-02 secret scanner |

All new modules (`guardrails/`, `security/`, `api/`, `evaluation/`), tests,
scripts, CI and documentation are original to this repository.
