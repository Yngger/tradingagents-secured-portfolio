"""QA-02 tests: deterministic paper-portfolio evaluation."""

from __future__ import annotations

import json

import pytest

from tradingagents.evaluation.paper import (
    Decision,
    PaperTradingReport,
    PriceBar,
    load_decisions_json,
    load_price_csv,
    render_report_markdown,
    simulate_paper_portfolio,
    synthetic_market,
)


def test_load_price_csv_reads_rows_and_rejects_bad_files(tmp_path):
    good = tmp_path / "good.csv"
    good.write_text("date,open,close\n2024-01-02,100,101\n2024-01-03,101,102\n", encoding="utf-8")
    bars = load_price_csv(good)
    assert bars == [PriceBar("2024-01-02", 100.0, 101.0), PriceBar("2024-01-03", 101.0, 102.0)]

    cases = {
        "missing.csv": "date,open\n2024-01-02,100\n",
        "unsorted.csv": "date,open,close\n2024-01-03,1,1\n2024-01-02,1,1\n",
        "duplicate.csv": "date,open,close\n2024-01-02,1,1\n2024-01-02,1,1\n",
        "negative.csv": "date,open,close\n2024-01-02,-1,1\n2024-01-03,1,1\n",
        "baddate.csv": "date,open,close\n2024/01/02,1,1\n2024-01-03,1,1\n",
        "single.csv": "date,open,close\n2024-01-02,1,1\n",
        "nonnumeric.csv": "date,open,close\n2024-01-02,abc,1\n2024-01-03,1,1\n",
    }
    for name, content in cases.items():
        path = tmp_path / name
        path.write_text(content, encoding="utf-8")
        with pytest.raises(ValueError):
            load_price_csv(path)


def test_load_decisions_json_accepts_list_and_wrapper(tmp_path):
    path = tmp_path / "decisions.json"
    path.write_text(
        json.dumps({"decisions": [{"date": "2024-01-03", "rating": "Buy"}, {"date": "2024-01-02", "rating": "Hold"}]}),
        encoding="utf-8",
    )
    decisions = load_decisions_json(path)
    assert [d.date for d in decisions] == ["2024-01-02", "2024-01-03"]
    assert [d.rating for d in decisions] == ["Hold", "Buy"]


def test_load_decisions_json_rejects_invalid_input(tmp_path):
    bad_payloads = [
        "{not json",
        json.dumps({"decisions": [{"date": "2024-01-02", "rating": "Strong Buy"}]}),
        json.dumps([{"date": "2024-01-02", "rating": "Buy"}, {"date": "2024-01-02", "rating": "Sell"}]),
        json.dumps([{"date": "bad", "rating": "Buy"}]),
        json.dumps("nope"),
    ]
    for index, payload in enumerate(bad_payloads):
        path = tmp_path / f"bad{index}.json"
        path.write_text(payload, encoding="utf-8")
        with pytest.raises(ValueError):
            load_decisions_json(path)


def test_decision_executes_at_next_open_not_decision_day_price():
    bars = [
        PriceBar("2024-01-01", 100, 100),
        PriceBar("2024-01-02", 110, 110),
        PriceBar("2024-01-03", 121, 121),
    ]
    report = simulate_paper_portfolio(
        bars,
        [Decision("2024-01-01", "Buy")],
        initial_capital=1000,
        max_position_pct=10,
        cost_bps=5,
    )
    # Target notional is 10% of 1000 = 100 at the next open (110), fee 0.05:
    # 0.909... units are bought and marked to the final close (121).
    assert report.trades == 1
    assert report.final_equity == pytest.approx(899.95 + (100 / 110) * 121)
    # If execution had used the decision day's close (100), equity would be 1021.
    assert report.final_equity < 1021


def test_review_is_never_traded():
    bars = [PriceBar("2024-01-01", 100, 100), PriceBar("2024-01-02", 120, 120), PriceBar("2024-01-03", 130, 130)]
    report = simulate_paper_portfolio(bars, [Decision("2024-01-01", "REVIEW")], initial_capital=1000, cost_bps=0)
    assert report.trades == 0
    assert report.reviews_blocked == 1
    assert report.decisions_applied == 0
    assert report.final_equity == 1000
    assert all(value == 1000 for _day, value in report.equity_curve)


def test_hold_keeps_the_position_and_sell_liquidates():
    bars = [
        PriceBar("2024-01-01", 100, 100),
        PriceBar("2024-01-02", 100, 110),
        PriceBar("2024-01-03", 110, 120),
        PriceBar("2024-01-04", 120, 120),
    ]
    report = simulate_paper_portfolio(
        bars,
        [Decision("2024-01-01", "Buy"), Decision("2024-01-02", "Hold"), Decision("2024-01-03", "Sell")],
        initial_capital=1000,
        max_position_pct=10,
        cost_bps=0,
    )
    assert report.trades == 2
    # Bought 1 unit for 100 at the 2024-01-02 open, sold 1 unit for 120 at the 2024-01-04 open.
    assert report.final_equity == pytest.approx(1020)
    assert report.decisions_applied == 3


def test_costs_reduce_equity_and_increase_turnover():
    bars = [PriceBar("2024-01-01", 100, 100), PriceBar("2024-01-02", 100, 100), PriceBar("2024-01-03", 100, 100)]
    decisions = [Decision("2024-01-01", "Buy")]
    free = simulate_paper_portfolio(bars, decisions, initial_capital=1000, cost_bps=0)
    costly = simulate_paper_portfolio(bars, decisions, initial_capital=1000, cost_bps=100)
    assert free.final_equity == pytest.approx(1000)
    assert costly.final_equity == pytest.approx(999)
    assert costly.turnover == pytest.approx(0.1)
    assert free.turnover == pytest.approx(0.1)


def test_position_cap_is_applied():
    bars = [PriceBar("2024-01-01", 100, 100), PriceBar("2024-01-02", 100, 100), PriceBar("2024-01-03", 100, 100)]
    report = simulate_paper_portfolio(
        bars, [Decision("2024-01-01", "Buy")], initial_capital=1000, max_position_pct=10, cost_bps=0
    )
    # 10% of 1000 buys 1 unit at 100; the remaining 900 stays in cash.
    assert report.trades == 1
    assert report.final_equity == pytest.approx(1000)
    assert report.turnover == pytest.approx(0.1)


def test_decisions_outside_the_price_window_are_ignored():
    bars = [PriceBar("2024-01-02", 100, 100), PriceBar("2024-01-03", 101, 101)]
    report = simulate_paper_portfolio(
        bars,
        [Decision("2024-01-01", "Buy"), Decision("2024-01-03", "Sell")],
        initial_capital=1000,
    )
    assert report.decisions_total == 2
    assert report.decisions_ignored == 2
    assert report.trades == 0


def test_hit_rate_uses_forward_return_direction():
    rising = [PriceBar(f"2024-01-0{i}", 100 + i, 101 + i) for i in range(1, 8)]
    report_up = simulate_paper_portfolio(rising, [Decision("2024-01-01", "Buy")], initial_capital=1000)
    assert report_up.directional_calls == 1
    assert report_up.hit_rate == 1.0

    falling = [PriceBar(f"2024-01-0{i}", 100 - i, 99 - i) for i in range(1, 8)]
    report_down = simulate_paper_portfolio(falling, [Decision("2024-01-01", "Buy")], initial_capital=1000)
    assert report_down.hit_rate == 0.0

    flat = [PriceBar("2024-01-01", 100, 100), PriceBar("2024-01-02", 100, 100), PriceBar("2024-01-03", 100, 100)]
    report_flat = simulate_paper_portfolio(flat, [Decision("2024-01-01", "Buy")], initial_capital=1000)
    assert report_flat.directional_calls == 0
    assert report_flat.hit_rate is None


def test_invalid_simulation_inputs_are_rejected():
    bars = [PriceBar("2024-01-01", 100, 100), PriceBar("2024-01-02", 101, 101)]
    with pytest.raises(ValueError):
        simulate_paper_portfolio(bars, [], max_position_pct=0)
    with pytest.raises(ValueError):
        simulate_paper_portfolio(bars, [], cost_bps=-1)
    with pytest.raises(ValueError):
        simulate_paper_portfolio(bars, [Decision("2024-01-01", "Strong Buy")])
    with pytest.raises(ValueError):
        simulate_paper_portfolio(bars, [Decision("2024-01-01", "Buy"), Decision("2024-01-01", "Sell")])
    with pytest.raises(ValueError):
        simulate_paper_portfolio([PriceBar("2024-01-01", 100, 100)], [])


def test_synthetic_market_is_deterministic_and_weekday_only():
    a = synthetic_market(bars=30, seed=7)
    b = synthetic_market(bars=30, seed=7)
    c = synthetic_market(bars=30, seed=8)
    assert a == b
    assert a != c
    assert len(a) == 30
    assert all(bar.open > 0 and bar.close > 0 for bar in a)
    from datetime import date

    assert all(date.fromisoformat(bar.date).weekday() < 5 for bar in a)
    with pytest.raises(ValueError):
        synthetic_market(bars=1)


def test_report_serialises_and_renders():
    bars = synthetic_market(bars=120, seed=3)
    decisions = [
        Decision(bars[i].date, rating)
        for i, rating in zip(range(0, 100, 10), ["Buy", "Overweight", "REVIEW", "Sell", "Hold", "Buy", "Underweight", "Hold", "Buy", "Sell"], strict=True)
    ]
    report = simulate_paper_portfolio(bars, decisions, initial_capital=100_000)
    assert isinstance(report, PaperTradingReport)
    payload = report.as_dict()
    json.dumps(payload)
    assert payload["reviews_blocked"] == 1
    assert payload["max_drawdown"] >= 0
    assert len(payload["equity_curve"]) == 120
    markdown = render_report_markdown(report)
    assert "Paper-trading evaluation" in markdown
    assert "REVIEW blocked" in markdown
    assert "Max drawdown" in markdown
