# ADR 005 — Structured Osborn-style debate with structural convergence

- Status: Accepted
- Date: 2026-12-21
- Requirements: FR-01, FR-02

## Context

Upstream bull and bear researchers exchange free-form prose for
`max_debate_rounds`; the Research Manager reads the prose, and termination is
only the round cap. Nothing records whether positions converged, what evidence
each side offered in a structured form, or why the debate stopped. The
assignment brief suggests applying a requirements-engineering technique such as
Osborn's method to make the discussion more effective.

## Decision

Add `src/tradingagents/debate/cards.py` and wire it into the two researcher
nodes and the Research Manager.

1. **Osborn rules in prompts** — each side must follow *defer judgement,
   pursue quantity, build on the other side's ideas, combine and improve*, and
   must emit a fenced JSON array of 1–4 idea cards before its narrative:
   `{"claim", "evidence", "stance", "uncertainty"}`.
2. **Deterministic parsing** — fenced/bare/embedded JSON is parsed; stance
   aliases (`bullish` → `bull`, `strongly bullish` → `strong_bull`) and
   uncertainty aliases are normalised; cards missing any field or carrying an
   unknown value are dropped, never invented. Card ids are stable
   (`B1-1` for the first bull card of round 1, `S1-1` for bear).
3. **State contract** — `InvestDebateState` gains `cards`, `rounds`, `converged`,
   `convergence_rounds`, `termination_reason`. The bear node closes each round
   and appends a record with both sides' stance signatures and card ids.
4. **Structural convergence** — a round converges only when both sides have
   non-empty stance signatures in two consecutive rounds and each side's
   signature is unchanged. Empty signatures never converge, so missing
   structured output cannot masquerade as agreement. Earliest convergence is
   round 2.
5. **Routing and termination record** — `ConditionalLogic.should_continue_debate`
   checks `converged` first, then the round cap; zero rounds routes directly to
   the Research Manager. The Research Manager receives a digest of all cards,
   is instructed to adjudicate from them and cite card ids, and validates the
   final record: `termination_reason` is `"converged"` only with a positive
   `convergence_rounds`, otherwise `"max_rounds"` and `None`.

## Alternatives considered

- **Keep free-form debate and count rounds only** — simple, but no structured
  evidence, no convergence signal, and why the debate stopped is implicit.
- **Ask an LLM whether the debate converged** — non-deterministic and
  unauditable; convergence is a structural comparison of cards.
- **Reject the whole run when output is malformed** — harsher than needed:
  malformed cards are dropped, the narrative still enters history, and the
  debate simply cannot report convergence.

## Consequences

- Live models that ignore the JSON instruction fall back to prose and the
  debate terminates at the cap with `max_rounds`, which is honest.
- Prompt/response fixtures were updated only where the new contract requires
  it (scripted end-to-end models emit no cards, so they terminate at the cap).
