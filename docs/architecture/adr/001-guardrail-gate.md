# ADR 001 — Deterministic guardrail gate before publication

- Status: Accepted
- Date: 2026-12-21
- Requirements: GRD-01, GRD-02, GRD-03

## Context

The upstream graph lets the Portfolio Manager's free-text decision flow directly
to report writers, the memory log and the API. The rating is model output and
the position size is prose. A malformed, ambiguous or over-concentrated decision
must not be treated as actionable merely because it is non-empty.

## Decision

Add a stdlib-only package `src/tradingagents/guardrails/` and wire it as the
final graph node.

1. **Rating gate (GRD-01)** — only the five canonical tradeable ratings
   (`Buy`, `Overweight`, `Hold`, `Underweight`, `Sell`, exact case after
   trimming) pass. `REVIEW` in any case, out-of-enum strings, empty values and
   non-string values resolve to `REVIEW`. If `final_rating` is absent, the gate
   reads an explicit `Rating: X` label from the decision text; conflicting labels
   fail closed. No LLM or third-party imports exist in the package (enforced by
   an AST test).
2. **Position-size gate (GRD-02)** — the decision must state one percentage of
   the portfolio at or below `MAX_POSITION_PCT = 10`. A range is judged by its
   upper bound; repeated identical values are fine; distinct values are
   ambiguous and vetoed. An explicitly labelled size (`Suggested position size:
   5%`, `Position sizing: 8%`, `allocate 6%`) takes precedence over incidental
   percentages later in the text (hard caps, scenario weights, stop-loss
   levels). Otherwise sentences/clauses about stop-loss, take-profit, return,
   drawdown or price target are ignored unless they also contain a sizing word.
   Leverage phrases (`1.5x`), `all in`, non-positive sizes and missing sizes are
   vetoed. The Portfolio Manager prompt explicitly requires an explicit
   percentage, never above 10%.
   *Post-verification note:* two real DeepSeek runs exposed edge cases — a
   labelled 5% size next to a 10% hard cap / 2-3% scenario weights, and the
   word `"allocation"` inside quoted prose near an unrelated 25%. The parser now
   prefers the labelled size and requires `:`/`=` (or the verb `allocate`) for
   an explicit label; both cases are regression-tested in `test_guardrails.py`.
3. **Trade-date gate (GRD-03)** — `trade_date` must be a canonical
   `YYYY-MM-DD` date no later than today (UTC).
4. **Aggregation and wiring** — the gate result is a plain conjunction (`passed =
   all checks passed`). Any veto publishes `REVIEW`; an exception inside a check
   is recorded as `check_error` and fails closed. `guardrail_node` is inserted
   between `Portfolio Manager` and `END` in `graph/setup.py`, writing the guarded
   `final_rating` and the full JSON-safe verdict to `guardrail_result`. Upstream
   `run_rating` and report writers read `final_rating`, so blocked decisions show
   `REVIEW` downstream without changing consumers.

## Alternatives considered

- **Prompt the model to self-check** — rejected: model self-checks inherit the
  same injection and non-determinism risks and cannot be exhaustively tested
  offline.
- **Treat REVIEW as Hold** — rejected: it would turn unusable output into a
  tradeable instruction; upstream's fail-safe and this gate both keep REVIEW.
- **Parse position size with an LLM extractor** — rejected: adds cost, latency
  and non-determinism to a safety check.

## Consequences

- Decisions without an explicit percentage are blocked to REVIEW. This is
  deliberate (fail closed) and is why the Portfolio Manager prompt was updated.
- Range sizing is intentionally conservative (upper bound is checked).
- Text parsing is bounded by explicit wording; unusual phrasing fails closed.
