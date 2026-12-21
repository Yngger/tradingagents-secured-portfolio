# ADR 006 — Cost levers and per-call token metering

- Status: Accepted
- Date: 2026-12-21
- Requirements: FR-03, FR-04

## Context

Upstream ships with generous defaults (`max_tool_rounds=20`,
`news_article_limit=20`, five global news queries) and reports token usage only
through the CLI stats handler. A headless/API run cannot see how many tokens it
spent, which agent spent them, or how many calls were made and failed.

## Decision

1. **Default cost levers (FR-03)** — `build_default_config()` defaults:
   `max_tool_rounds = 8`, `news_article_limit = 8`,
   `global_news_queries` = three queries (Fed/rates, S&P/earnings/GDP,
   geopolitical risk), `global_news_article_limit = 10`,
   `max_debate_rounds = 1`. `TRADINGAGENTS_NEWS_ARTICLE_LIMIT` and
   `TRADINGAGENTS_GLOBAL_NEWS_ARTICLE_LIMIT` join the existing env override
   table. Invalid numeric values raise `ValueError` rather than silently
   falling back.
2. **Metering (FR-04)** — `src/tradingagents/telemetry/usage.py` adds
   `UsageMeter`, a thread-safe LangChain callback handler. Each LLM call creates
   one `UsageRecord` (`call_index`, agent, model, input/output/total tokens,
   error flag). Agent attribution uses callback metadata (`langgraph_node`) or
   tags; missing identity becomes `unknown`. Failed calls are recorded with zero
   tokens and `error=True`. `usage_summary` aggregates per-agent counters and
   asserts totals equal the sum of per-call records.
3. **Exposure** — `TradingAgentsGraph` creates one meter per graph, resets it at
   the start of `_run_graph`, injects it into the graph invocation's callback
   config (so it works regardless of provider client wiring), and attaches
   `final_state["usage"]` after the run. The API runner copies usage into
   `RunnerResult.usage`, the job view exposes it, and FastAPI responses include
   it. The CLI stats handler continues to work independently.

## Alternatives considered

- **Estimate tokens with a local tokenizer** — provider counts vary by model
  and chat template; real usage metadata is authoritative.
- **Parse CLI stats output** — not programmatic and unavailable to API/headless
  callers.
- **Wrap every agent's LLM in a proxy** — invasive across analysis factories
  and structured-output paths; callback propagation through the graph config
  covers every call including structured invocations.

## Consequences

- Offline scripted models carry no usage metadata, so their records show
  `calls ≥ 1` with zero tokens; the test asserts wiring and sum consistency.
- Without a measured live Before/After batch in this repository I do not claim
  a token-reduction percentage; the levers are enforced by config and tests,
  and metering makes future benchmarking direct.
- A per-key token budget is a natural next step (recorded in the threat model).
