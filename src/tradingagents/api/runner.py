"""Analysis runners behind the API.

``GraphRunner`` runs the real multi-agent graph. ``DeterministicRunner`` is a
network-free stand-in for demos, UI work and integration tests; it never calls a
model. Tests may inject any object with a ``run(request) -> RunnerResult`` method.
"""

from __future__ import annotations

import html
import tempfile
from pathlib import Path
from typing import Protocol

from tradingagents.api.schemas import AnalysisRequest
from tradingagents.api.store import RunnerResult

MAX_DECISION_CHARS = 50_000


class AnalysisRunner(Protocol):
    def run(self, request: AnalysisRequest) -> RunnerResult: ...


class DeterministicRunner:
    """Network-free runner for demo mode and tests."""

    def run(self, request: AnalysisRequest) -> RunnerResult:
        ticker = html.escape(request.ticker)
        trade_date = html.escape(request.trade_date)
        decision = (
            f"Rating: Hold\n\n"
            f"Executive Summary: Demo analysis for {request.ticker} on {request.trade_date}. "
            f"Suggested position size: 5% of portfolio.\n\n"
            f"Investment Thesis: Deterministic demo output; no market data was fetched."
        )
        report_html = (
            "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>{ticker} demo report</title></head><body>"
            f"<h1>{ticker} — {trade_date}</h1>"
            "<p>Demo mode: deterministic response, no LLM or vendor call.</p>"
            "<p>Rating: Hold</p></body></html>"
        )
        return RunnerResult(
            rating="Hold",
            decision=decision,
            executive_summary="Demo analysis; suggested position size 5% of portfolio.",
            guard_passed=True,
            report_html=report_html,
        )


class GraphRunner:
    """Run the vendored multi-agent graph and return its guarded decision."""

    def __init__(self, config: dict | None = None):
        self._config_overrides = dict(config or {})

    def run(self, request: AnalysisRequest) -> RunnerResult:
        from tradingagents.default_config import build_default_config
        from tradingagents.graph.trading_graph import TradingAgentsGraph
        from tradingagents.guardrails.gate import evaluate_gate
        from tradingagents.portfolio import PortfolioContext
        from tradingagents.reporting import write_report_tree

        config = build_default_config()
        config.update(self._config_overrides)
        graph = TradingAgentsGraph(
            selected_analysts=tuple(request.analysts),
            debug=False,
            config=config,
        )
        portfolio = (
            PortfolioContext.model_validate(request.portfolio)
            if request.portfolio is not None
            else None
        )
        final_state, _signal = graph.propagate(
            request.ticker,
            request.trade_date,
            portfolio=portfolio,
        )

        try:
            gate = evaluate_gate(final_state)
            guard_passed: bool | None = gate.passed
            rating = gate.published_rating
        except Exception:
            guard_passed = False
            rating = "REVIEW"

        decision = str(final_state.get("final_trade_decision") or "")[:MAX_DECISION_CHARS]
        report_html: str | None = None
        with tempfile.TemporaryDirectory(prefix="tradingagents-api-report-") as tmp:
            report_path = write_report_tree(
                final_state,
                request.ticker,
                tmp,
                settings=graph.run_settings(),
            )
            html_path = Path(report_path).with_name("complete_report.html")
            if html_path.exists():
                report_html = html_path.read_text(encoding="utf-8")

        usage = final_state.get("usage")
        return RunnerResult(
            rating=rating,
            decision=decision,
            executive_summary=None,
            guard_passed=guard_passed,
            usage=usage if isinstance(usage, dict) else None,
            report_html=report_html,
        )


def build_runner(demo_mode: bool, config: dict | None = None) -> AnalysisRunner:
    if demo_mode:
        return DeterministicRunner()
    return GraphRunner(config=config)
