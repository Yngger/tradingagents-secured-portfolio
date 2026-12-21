"""QA-02: deterministic paper-portfolio evaluation of rating decisions.

The simulator is deliberately small and auditable:

* A decision dated ``D`` is executed at the **open of the next trading bar**,
  never at a price from ``D`` itself, so the evaluation cannot look ahead.
* Long-only. ``Buy`` targets the full position cap, ``Overweight`` half the cap,
  ``Underweight`` / ``Sell`` target cash, ``Hold`` keeps the current position.
* ``REVIEW`` is never traded: the decision is counted as blocked and the book is
  left unchanged (GRD-01).
* Every trade pays ``cost_bps`` on its notional; fractional units are allowed.
* Metrics are computed from the daily mark-to-close equity curve.

This is an evaluation tool, not an execution engine or investment advice.
"""

from __future__ import annotations

import csv
import json
import math
import random
import statistics
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from tradingagents.guardrails.gate import CANONICAL_RATINGS, RATING_REVIEW

_RATING_TARGET_FRACTION = {
    "Buy": 1.0,
    "Overweight": 0.5,
    "Hold": None,       # keep the current position
    "Underweight": 0.0,
    "Sell": 0.0,
    RATING_REVIEW: None,  # blocked: no trade at all
}
_DIRECTION = {"Buy": 1, "Overweight": 1, "Underweight": -1, "Sell": -1}


@dataclass(frozen=True)
class PriceBar:
    date: str
    open: float
    close: float


@dataclass(frozen=True)
class Decision:
    date: str
    rating: str


@dataclass(frozen=True)
class PaperTradingReport:
    bars: int
    initial_capital: float
    final_equity: float
    total_return: float
    cagr: float | None
    annualized_volatility: float
    sharpe_ratio: float | None
    max_drawdown: float
    calmar_ratio: float | None
    trades: int
    turnover: float
    decisions_total: int
    decisions_applied: int
    decisions_ignored: int
    reviews_blocked: int
    directional_calls: int
    hit_rate: float | None
    benchmark_total_return: float
    excess_return: float
    equity_curve: tuple[tuple[str, float], ...]
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "bars": self.bars,
            "initial_capital": self.initial_capital,
            "final_equity": self.final_equity,
            "total_return": self.total_return,
            "cagr": self.cagr,
            "annualized_volatility": self.annualized_volatility,
            "sharpe_ratio": self.sharpe_ratio,
            "max_drawdown": self.max_drawdown,
            "calmar_ratio": self.calmar_ratio,
            "trades": self.trades,
            "turnover": self.turnover,
            "decisions_total": self.decisions_total,
            "decisions_applied": self.decisions_applied,
            "decisions_ignored": self.decisions_ignored,
            "reviews_blocked": self.reviews_blocked,
            "directional_calls": self.directional_calls,
            "hit_rate": self.hit_rate,
            "benchmark_total_return": self.benchmark_total_return,
            "excess_return": self.excess_return,
            "equity_curve": [[d, round(v, 2)] for d, v in self.equity_curve],
            "notes": list(self.notes),
        }


def _validate_iso_date(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"date must be a string, got {type(value).__name__}")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"invalid date {value!r}; expected YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"invalid date {value!r}; expected YYYY-MM-DD")
    return value


def _positive_finite(value: float, label: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{label} must be a positive finite number, got {value!r}")
    return number


def load_price_csv(path: str | Path) -> list[PriceBar]:
    """Load ``date,open,close`` rows, rejecting gaps, duplicates and bad prices."""
    bars: list[PriceBar] = []
    seen: set[str] = set()
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("price CSV is empty")
        fields = {name.strip().lower(): name for name in reader.fieldnames}
        for required in ("date", "open", "close"):
            if required not in fields:
                raise ValueError(f"price CSV is missing required column {required!r}")
        for line_number, row in enumerate(reader, start=2):
            try:
                day = _validate_iso_date((row[fields["date"]] or "").strip())
                open_price = _positive_finite(row[fields["open"]], "open")
                close_price = _positive_finite(row[fields["close"]], "close")
            except (TypeError, ValueError) as exc:
                raise ValueError(f"price CSV line {line_number}: {exc}") from exc
            if day in seen:
                raise ValueError(f"price CSV has duplicate date {day}")
            if bars and day < bars[-1].date:
                raise ValueError(f"price CSV is not sorted ascending at {day}")
            seen.add(day)
            bars.append(PriceBar(date=day, open=open_price, close=close_price))
    if len(bars) < 2:
        raise ValueError("price CSV must contain at least two bars")
    return bars


def load_decisions_json(path: str | Path) -> list[Decision]:
    """Load a JSON list of ``{"date": ..., "rating": ...}`` decisions."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"decisions file is not valid JSON: {exc}") from exc
    if isinstance(raw, dict) and "decisions" in raw:
        raw = raw["decisions"]
    if not isinstance(raw, list):
        raise ValueError("decisions must be a JSON list or an object with a 'decisions' list")
    decisions: list[Decision] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"decision {index} must be an object")
        day = _validate_iso_date(item.get("date"))
        rating = item.get("rating")
        if rating not in CANONICAL_RATINGS:
            raise ValueError(
                f"decision {index} has invalid rating {rating!r}; expected one of {sorted(CANONICAL_RATINGS)}"
            )
        if day in seen:
            raise ValueError(f"duplicate decision for {day}")
        seen.add(day)
        decisions.append(Decision(date=day, rating=rating))
    decisions.sort(key=lambda d: d.date)
    return decisions


def synthetic_market(start: str = "2024-01-02", bars: int = 252, seed: int = 42) -> list[PriceBar]:
    """Deterministic weekday price series for demos and tests (not real market data)."""
    if bars < 2:
        raise ValueError("bars must be at least 2")
    rng = random.Random(seed)
    cursor = date.fromisoformat(_validate_iso_date(start))
    price = 100.0
    result: list[PriceBar] = []
    while len(result) < bars:
        if cursor.weekday() < 5:
            open_price = price
            shock = rng.gauss(0.0004, 0.012)
            price = max(1.0, open_price * (1.0 + shock))
            result.append(PriceBar(cursor.isoformat(), round(open_price, 4), round(price, 4)))
        cursor += timedelta(days=1)
    return result


def _max_drawdown(equity: list[float]) -> float:
    peak = equity[0]
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


def _annualised_stats(equity: list[float]) -> tuple[float, float, float | None, float | None, float | None]:
    periods = len(equity) - 1
    if periods <= 0:
        return 0.0, 0.0, None, None, None
    total_return = equity[-1] / equity[0] - 1.0
    returns = [equity[i] / equity[i - 1] - 1.0 for i in range(1, len(equity)) if equity[i - 1] > 0]
    if not returns:
        return total_return, 0.0, None, None, None
    mean_daily = statistics.fmean(returns)
    std_daily = statistics.stdev(returns) if len(returns) > 1 else 0.0
    volatility = std_daily * math.sqrt(252)
    sharpe = (mean_daily / std_daily * math.sqrt(252)) if std_daily > 0 else None
    growth = equity[-1] / equity[0]
    cagr = (growth ** (252 / periods) - 1.0) if growth > 0 else None
    return total_return, volatility, sharpe, cagr, None


def simulate_paper_portfolio(
    bars: list[PriceBar],
    decisions: list[Decision],
    *,
    initial_capital: float = 100_000.0,
    max_position_pct: float = 10.0,
    cost_bps: float = 5.0,
    hit_horizon_bars: int = 5,
) -> PaperTradingReport:
    """Simulate the decisions on ``bars`` and return performance metrics."""
    if len(bars) < 2:
        raise ValueError("at least two price bars are required")
    initial_capital = _positive_finite(initial_capital, "initial_capital")
    if not 0 < max_position_pct <= 100:
        raise ValueError("max_position_pct must be in (0, 100]")
    if cost_bps < 0:
        raise ValueError("cost_bps must be non-negative")
    if hit_horizon_bars < 1:
        raise ValueError("hit_horizon_bars must be at least 1")

    for earlier, later in zip(bars, bars[1:], strict=False):
        if later.date <= earlier.date:
            raise ValueError("bars must be sorted ascending by date with unique dates")

    ordered = sorted(decisions, key=lambda d: d.date)
    seen_dates: set[str] = set()
    for decision in ordered:
        _validate_iso_date(decision.date)
        if decision.rating not in CANONICAL_RATINGS:
            raise ValueError(f"invalid rating {decision.rating!r}")
        if decision.date in seen_dates:
            raise ValueError(f"duplicate decision for {decision.date}")
        seen_dates.add(decision.date)

    # Execution schedule: each decision executes at the next bar open strictly after its date.
    schedule: dict[int, list[Decision]] = {}
    ignored = 0
    for decision in ordered:
        if decision.date < bars[0].date:
            ignored += 1
            continue
        execution_index = next(
            (i for i, bar in enumerate(bars) if bar.date > decision.date),
            None,
        )
        if execution_index is None:
            ignored += 1
            continue
        schedule.setdefault(execution_index, []).append(decision)

    cost_rate = cost_bps / 10_000.0
    cap_fraction = max_position_pct / 100.0
    cash = initial_capital
    units = 0.0
    trades = 0
    total_notional = 0.0
    reviews_blocked = 0
    applied = 0
    directional_hits: list[bool] = []

    equity_curve: list[tuple[str, float]] = []

    for i, bar in enumerate(bars):
        # 1) Execute scheduled decisions at this bar's open.
        for decision in schedule.get(i, ()):
            target_fraction = _RATING_TARGET_FRACTION[decision.rating]
            if decision.rating == RATING_REVIEW:
                reviews_blocked += 1
                continue
            applied += 1
            direction = _DIRECTION.get(decision.rating)
            if direction is not None:
                end_index = min(i + hit_horizon_bars, len(bars) - 1)
                forward_return = bars[end_index].close / bar.open - 1.0
                if forward_return != 0:
                    directional_hits.append((forward_return > 0) == (direction > 0))
            if target_fraction is None:  # Hold: keep current exposure
                continue
            equity_at_open = cash + units * bar.open
            target_value = equity_at_open * cap_fraction * target_fraction
            target_units = target_value / bar.open if bar.open > 0 else 0.0
            delta = target_units - units
            if abs(delta) * bar.open < 1e-9:
                continue
            if delta > 0:
                # Never spend more cash than available, including the fee.
                affordable = max(0.0, cash / (bar.open * (1.0 + cost_rate)))
                if delta > affordable:
                    delta = affordable
                if delta <= 0:
                    continue
                notional = delta * bar.open
                fee = notional * cost_rate
                cash -= notional + fee
                units += delta
            else:
                sell_units = min(units, -delta)
                if sell_units <= 0:
                    continue
                notional = sell_units * bar.open
                fee = notional * cost_rate
                cash += notional - fee
                units -= sell_units
            trades += 1
            total_notional += notional

        # 2) Mark to close.
        equity_curve.append((bar.date, cash + units * bar.close))

    equities = [value for _day, value in equity_curve]
    total_return, volatility, sharpe, cagr, _ = _annualised_stats([initial_capital] + equities)
    # _annualised_stats expects the starting capital as the first point.
    max_drawdown = _max_drawdown([initial_capital] + equities)
    calmar = (cagr / max_drawdown) if (cagr is not None and max_drawdown > 0) else None
    benchmark_return = bars[-1].close / bars[0].open - 1.0
    hit_rate = (sum(directional_hits) / len(directional_hits)) if directional_hits else None

    notes = [
        "Decisions execute at the next bar's open; no same-bar or look-ahead execution.",
        "Long-only; Underweight and Sell target cash, Hold keeps the current position.",
        "REVIEW is blocked and never traded.",
        f"Costs: {cost_bps:g} bps on traded notional; fractional units allowed.",
    ]
    return PaperTradingReport(
        bars=len(bars),
        initial_capital=initial_capital,
        final_equity=equities[-1],
        total_return=total_return,
        cagr=cagr,
        annualized_volatility=volatility,
        sharpe_ratio=sharpe,
        max_drawdown=max_drawdown,
        calmar_ratio=calmar,
        trades=trades,
        turnover=(total_notional / initial_capital),
        decisions_total=len(ordered),
        decisions_applied=applied,
        decisions_ignored=ignored,
        reviews_blocked=reviews_blocked,
        directional_calls=len(directional_hits),
        hit_rate=hit_rate,
        benchmark_total_return=benchmark_return,
        excess_return=total_return - benchmark_return,
        equity_curve=tuple(equity_curve),
        notes=tuple(notes),
    )


def render_report_markdown(report: PaperTradingReport, title: str = "Paper-trading evaluation") -> str:
    """Render a compact markdown summary of a report."""
    def pct(value: float | None) -> str:
        return "n/a" if value is None else f"{value * 100:+.2f}%"

    def magnitude(value: float | None) -> str:
        return "n/a" if value is None else f"{value * 100:.2f}%"

    def num(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.2f}"

    lines = [
        f"# {title}",
        "",
        f"- Bars evaluated: {report.bars}",
        f"- Initial capital: {report.initial_capital:,.2f}",
        f"- Final equity: {report.final_equity:,.2f}",
        f"- Total return: {pct(report.total_return)} (benchmark {pct(report.benchmark_total_return)}, excess {pct(report.excess_return)})",
        f"- CAGR: {pct(report.cagr)}",
        f"- Annualised volatility: {magnitude(report.annualized_volatility)}",
        f"- Sharpe ratio: {num(report.sharpe_ratio)}",
        f"- Max drawdown: {magnitude(report.max_drawdown)}",
        f"- Calmar ratio: {num(report.calmar_ratio)}",
        f"- Trades: {report.trades} · turnover {report.turnover:.2f}x · hit rate {pct(report.hit_rate)} "
        f"({report.directional_calls} directional calls)",
        f"- Decisions: {report.decisions_total} total · {report.decisions_applied} applied · "
        f"{report.reviews_blocked} REVIEW blocked · {report.decisions_ignored} ignored",
        "",
        "Notes:",
        *(f"- {note}" for note in report.notes),
        "",
    ]
    return "\n".join(lines)


__all__ = [
    "Decision",
    "PaperTradingReport",
    "PriceBar",
    "load_decisions_json",
    "load_price_csv",
    "render_report_markdown",
    "simulate_paper_portfolio",
    "synthetic_market",
]
