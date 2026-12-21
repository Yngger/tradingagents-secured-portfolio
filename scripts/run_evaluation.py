"""Run the paper-portfolio evaluation offline.

Two modes:

* ``--demo`` builds a deterministic synthetic price series and a transparent
  momentum rule with occasional REVIEW decisions. This exercises the simulator
  and produces reproducible numbers; it is NOT a measure of LLM alpha.
* ``--prices PATH --decisions PATH`` evaluates real ``date,open,close`` bars and
  a JSON decision list exported from runs.

Outputs JSON and Markdown to ``--output-dir`` (default ``docs/evaluation/results``).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from tradingagents.evaluation.paper import (  # noqa: E402
    Decision,
    load_decisions_json,
    load_price_csv,
    render_report_markdown,
    simulate_paper_portfolio,
    synthetic_market,
)


def demo_decisions(bars) -> list[Decision]:
    """Deterministic momentum rule + periodic REVIEW; illustrative only."""
    decisions: list[Decision] = []
    review_every = 17
    for index in range(5, len(bars) - 1, 5):
        change = bars[index].close / bars[index - 5].close - 1.0
        if len(decisions) % review_every == review_every - 1:
            rating = "REVIEW"
        elif change > 0.01:
            rating = "Buy"
        elif change > 0.003:
            rating = "Overweight"
        elif change < -0.01:
            rating = "Sell"
        elif change < -0.003:
            rating = "Underweight"
        else:
            rating = "Hold"
        decisions.append(Decision(bars[index].date, rating))
    return decisions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="use synthetic deterministic data")
    parser.add_argument("--prices", type=Path, help="CSV with date,open,close columns")
    parser.add_argument("--decisions", type=Path, help="JSON list of {date, rating}")
    parser.add_argument("--bars", type=int, default=252, help="synthetic bars in demo mode")
    parser.add_argument("--seed", type=int, default=42, help="synthetic data seed")
    parser.add_argument("--cost-bps", type=float, default=5.0, help="transaction cost in bps")
    parser.add_argument("--max-position-pct", type=float, default=10.0, help="position cap")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "docs" / "evaluation" / "results")
    args = parser.parse_args(argv)

    if args.demo:
        bars = synthetic_market(bars=args.bars, seed=args.seed)
        decisions = demo_decisions(bars)
        title = "Synthetic demo evaluation (deterministic momentum rule, not LLM alpha)"
    else:
        if not args.prices or not args.decisions:
            parser.error("provide --demo or both --prices and --decisions")
        bars = load_price_csv(args.prices)
        decisions = load_decisions_json(args.decisions)
        title = "Paper-trading evaluation"

    report = simulate_paper_portfolio(
        bars,
        decisions,
        max_position_pct=args.max_position_pct,
        cost_bps=args.cost_bps,
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "paper_evaluation.json"
    md_path = args.output_dir / "paper_evaluation.md"
    json_path.write_text(json.dumps(report.as_dict(), indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_report_markdown(report, title=title), encoding="utf-8")
    print(render_report_markdown(report, title=title))
    print(f"Wrote {json_path} and {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
