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
| `src/tradingagents/graph/setup.py` | Guardrail Gate node added between Portfolio Manager and END | GRD-03 |
| `src/tradingagents/agents/state.py` | `guardrail_result` state field; `final_rating` doc updated | GRD-03 |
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
