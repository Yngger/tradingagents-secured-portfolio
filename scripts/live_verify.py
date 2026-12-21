"""Run one real end-to-end analysis (LLM + configured vendors) and save a summary.

Requires provider credentials in the environment (e.g. DEEPSEEK_API_KEY). The
script never prints or writes secrets; it saves the guarded result, structured
debate fields, token usage and the generated report under ``--out-dir``.

Example (DeepSeek, fundamentals analyst only, historical SEC EDGAR data):

    TRADINGAGENTS_LLM_PROVIDER=deepseek \
    DEEPSEEK_API_KEY=... \
    python scripts/live_verify.py --ticker NVDA --date 2026-11-19 --analysts fundamentals
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticker", default="NVDA")
    parser.add_argument("--date", default="2026-11-19", help="trade date YYYY-MM-DD")
    parser.add_argument("--analysts", default="fundamentals", help="comma-separated analyst keys")
    parser.add_argument("--provider", default=os.environ.get("TRADINGAGENTS_LLM_PROVIDER", "deepseek"))
    parser.add_argument("--quick-model", default=os.environ.get("TRADINGAGENTS_QUICK_THINK_LLM", "deepseek-flash"))
    parser.add_argument("--deep-model", default=os.environ.get("TRADINGAGENTS_DEEP_THINK_LLM", "deepseek-flash"))
    parser.add_argument("--max-tokens", type=int, default=4096)
    parser.add_argument("--max-tool-rounds", type=int, default=None)
    parser.add_argument("--news-article-limit", type=int, default=None)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "docs" / "evidence" / "live")
    args = parser.parse_args(argv)

    key_env = {
        "deepseek": "DEEPSEEK_API_KEY",
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "google": "GOOGLE_API_KEY",
    }.get(args.provider)
    if key_env and not os.environ.get(key_env):
        print(f"error: {key_env} is not set in the environment", file=sys.stderr)
        return 2

    from tradingagents.default_config import build_default_config
    from tradingagents.graph.trading_graph import TradingAgentsGraph
    from tradingagents.reporting import write_report_tree

    analysts = tuple(part.strip() for part in args.analysts.split(",") if part.strip())
    with tempfile.TemporaryDirectory(prefix="tradingagents-live-") as tmp:
        config = build_default_config()
        config.update(
            {
                "llm_provider": args.provider,
                "deep_think_llm": args.deep_model,
                "quick_think_llm": args.quick_model,
                "temperature": 0.0,
                "max_tokens": args.max_tokens,
                "max_debate_rounds": 1,
                "max_risk_discuss_rounds": 1,
                "results_dir": str(Path(tmp) / "results"),
                "data_cache_dir": str(Path(tmp) / "cache"),
                "memory_log_path": str(Path(tmp) / "memory" / "trading_memory.md"),
            }
        )
        if args.max_tool_rounds is not None:
            config["max_tool_rounds"] = args.max_tool_rounds
        if args.news_article_limit is not None:
            config["news_article_limit"] = args.news_article_limit

        started = time.monotonic()
        graph = TradingAgentsGraph(selected_analysts=analysts, debug=False, config=config)
        final_state, signal = graph.propagate(args.ticker, args.date)
        elapsed = round(time.monotonic() - started, 2)

        args.out_dir.mkdir(parents=True, exist_ok=True)
        report_dir = args.out_dir / "report"
        write_report_tree(final_state, args.ticker, report_dir, settings=graph.run_settings())

        debate = final_state.get("investment_debate_state", {})
        summary = {
            "ticker": args.ticker,
            "trade_date": args.date,
            "analysts": list(analysts),
            "provider": args.provider,
            "quick_model": config["quick_think_llm"],
            "deep_model": config["deep_think_llm"],
            "cost_levers": {
                "max_tool_rounds": config["max_tool_rounds"],
                "news_article_limit": config["news_article_limit"],
                "global_news_queries": len(config["global_news_queries"]),
            },
            "elapsed_seconds": elapsed,
            "published_rating": final_state.get("final_rating"),
            "signal": signal,
            "guardrail": {
                "passed": final_state.get("guardrail_result", {}).get("passed"),
                "published_rating": final_state.get("guardrail_result", {}).get("published_rating"),
                "position_pct": final_state.get("guardrail_result", {}).get("position_pct"),
                "checks": [
                    {"name": c.get("name"), "passed": c.get("passed"), "reason": c.get("reason")}
                    for c in final_state.get("guardrail_result", {}).get("checks", [])
                ],
            },
            "debate": {
                "termination_reason": debate.get("termination_reason"),
                "convergence_rounds": debate.get("convergence_rounds"),
                "converged": debate.get("converged"),
                "card_count": len(debate.get("cards", [])),
                "rounds": debate.get("rounds", []),
                "cards": debate.get("cards", []),
            },
            "usage": final_state.get("usage"),
            "report_markdown": str(report_dir / "complete_report.md"),
            "report_html": str(report_dir / "complete_report.html"),
        }
        summary["usage"] = summary["usage"] if isinstance(summary["usage"], dict) else None
        out_file = args.out_dir / "live_run_summary.json"
        out_file.write_text(json.dumps(summary, indent=2, default=str) + "\n", encoding="utf-8")
        print(json.dumps({k: summary[k] for k in (
            "ticker", "trade_date", "elapsed_seconds", "published_rating", "signal",
            "guardrail", "debate",
        )}, indent=2, default=str))
        if summary["usage"]:
            print("usage:", {k: summary["usage"][k] for k in ("calls", "input_tokens", "output_tokens", "total_tokens")})
        print("saved:", out_file)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
