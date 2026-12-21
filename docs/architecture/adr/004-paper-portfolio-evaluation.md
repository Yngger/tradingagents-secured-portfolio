# ADR 004 — Paper-portfolio evaluation without lookahead

- Status: Accepted
- Date: 2026-12-21
- Requirements: QA-02

## Context

Guardrails and security controls are testable offline, but I also want a
deterministic way to evaluate a sequence of ratings. The upstream backtest reads
settled memory-log entries and needs live LLM runs; it does not turn ratings into
an inspectable equity curve. I need a small evaluator whose assumptions are
explicit and unit-testable.

## Decision

`src/tradingagents/evaluation/paper.py` simulates a long-only book from
`date,open,close` bars and dated ratings:

- **No lookahead** — a decision dated `D` executes at the open of the first bar
  strictly after `D`; decisions before the first bar or on the last bar count as
  ignored.
- **Mapping** — `Buy` targets the full position cap (default 10% of equity),
  `Overweight` half the cap, `Underweight`/`Sell` target cash, `Hold` keeps the
  current position, `REVIEW` is never traded and is counted.
- **Costs** — `cost_bps` on traded notional; buys never spend cash they do not
  have including the fee.
- **Metrics** — total return, CAGR (252 bars), annualised volatility, Sharpe
  (risk-free 0), max drawdown, Calmar, trades, turnover, directional hit rate
  over the next `hit_horizon_bars` closes, buy-and-hold benchmark and excess
  return.
- **Validation** — CSV/JSON loaders reject missing columns, bad dates,
  duplicates, unsorted rows, non-positive prices and non-canonical ratings.

`scripts/run_evaluation.py --demo` creates a seeded synthetic weekday series and
a transparent 5-day momentum rule with periodic `REVIEW` decisions. It checks the
evaluator end to end and is explicitly **not** evidence of LLM alpha.

## Alternatives considered

- **Vectorised pandas backtest** — convenient but hides execution timing and
  cost logic; a small explicit loop is easier to audit and test.
- **Shorting on Underweight/Sell** — a rating is not a borrow instruction;
  long-only is safer and simpler.
- **Decision-day close execution** — optimistic and look-ahead biased; rejected.

## Consequences

- Fractional units keep the arithmetic independent of share price.
- The synthetic demo underperforms buy-and-hold because the 10% cap leaves most
  capital in cash in a rising series; reported transparently rather than tuned.
