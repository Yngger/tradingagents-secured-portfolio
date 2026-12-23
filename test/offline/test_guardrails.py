"""GRD-01/02/03 tests: deterministic guardrail gate and graph node."""

from __future__ import annotations

import ast
from datetime import date
from pathlib import Path

import pytest

from tradingagents.guardrails import gate
from tradingagents.guardrails.gate import (
    CHECK_DATE,
    CHECK_RATING,
    CHECK_SIZING,
    MAX_POSITION_PCT,
    RATING_REVIEW,
    TRADEABLE_RATINGS,
    VETO_DATE_FUTURE,
    VETO_DATE_INVALID,
    VETO_DATE_MISSING,
    VETO_RATING_CONFLICT,
    VETO_RATING_MISSING,
    VETO_RATING_OUT_OF_ENUM,
    VETO_RATING_REVIEW,
    VETO_SIZING_AMBIGUOUS,
    VETO_SIZING_LEVERAGE,
    VETO_SIZING_MISSING,
    VETO_SIZING_NON_POSITIVE,
    VETO_SIZING_OVER_CAP,
    VETO_SIZING_UNPARSEABLE,
    check_position_size,
    check_rating,
    check_trade_date,
    evaluate_gate,
)
from tradingagents.guardrails.node import GUARDRAIL_NODE, guardrail_node

TODAY = date(2026, 12, 21)
GOOD_DECISION = (
    "**Rating**: Buy\n\n"
    "**Executive Summary**: Enter gradually. Suggested position size: 5% of portfolio.\n\n"
    "**Investment Thesis**: Demand is strong and margins are improving."
)


def _state(**overrides):
    base = {
        "final_rating": "Buy",
        "final_trade_decision": GOOD_DECISION,
        "trade_date": "2026-11-19",
    }
    base.update(overrides)
    return base


# --- GRD-01 rating ---------------------------------------------------------


@pytest.mark.parametrize("rating", TRADEABLE_RATINGS)
def test_canonical_tradeable_ratings_pass(rating):
    result = check_rating(rating)
    assert result.passed is True
    assert result.details["published"] == rating


def test_rating_is_trimmed_but_case_is_exact():
    assert check_rating("  Buy  ").passed is True
    lower = check_rating("buy")
    assert lower.passed is False
    assert lower.reason == VETO_RATING_OUT_OF_ENUM


@pytest.mark.parametrize("value", ["REVIEW", "review", " Review "])
def test_review_is_recognised_and_vetoed(value):
    result = check_rating(value)
    assert result.passed is False
    assert result.reason == VETO_RATING_REVIEW
    assert result.details["published"] == RATING_REVIEW


@pytest.mark.parametrize("value", ["Strong Buy", "Overweight plus", "hold!", "", "   "])
def test_out_of_enum_and_empty_ratings_resolve_to_review(value):
    result = check_rating(value)
    assert result.passed is False
    assert result.details["published"] == RATING_REVIEW
    assert result.reason in {VETO_RATING_OUT_OF_ENUM, VETO_RATING_MISSING}


@pytest.mark.parametrize("value", [None, 123, 4.5, [], {}, True])
def test_non_string_ratings_fail_closed(value):
    result = check_rating(value)
    assert result.passed is False
    assert result.reason == VETO_RATING_MISSING
    assert result.details["published"] == RATING_REVIEW


# --- GRD-02 position size --------------------------------------------------


def test_position_size_within_cap_passes():
    decision = "**Executive Summary**: Suggested position size: 5% of portfolio."
    result = check_position_size(decision)
    assert result.passed is True
    assert result.details["value"] == 5.0
    assert result.details["cap"] == MAX_POSITION_PCT


def test_position_size_at_cap_passes():
    result = check_position_size("Position size: 10% of the portfolio.")
    assert result.passed is True
    assert result.details["value"] == 10.0


@pytest.mark.parametrize("text", ["Position size: 10.1%", "80% of portfolio", "Suggested position size: 25%"])
def test_position_size_over_cap_is_vetoed(text):
    result = check_position_size(text)
    assert result.passed is False
    assert result.reason == VETO_SIZING_OVER_CAP


def test_custom_cap_is_respected():
    assert check_position_size("Position size: 6%", max_position_pct=5).passed is False
    assert check_position_size("Position size: 6%", max_position_pct=7).passed is True


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "Enter gradually with a small starter position.",
        "Position size: half the portfolio.",
    ],
)
def test_missing_or_unparseable_size_fails_closed(text):
    result = check_position_size(text)
    assert result.passed is False
    assert result.reason in {VETO_SIZING_MISSING, VETO_SIZING_UNPARSEABLE}


@pytest.mark.parametrize("text", [None, 5, ["5%"]])
def test_non_text_size_input_fails_closed(text):
    result = check_position_size(text)
    assert result.passed is False
    assert result.reason == VETO_SIZING_MISSING


@pytest.mark.parametrize("text", ["all in", "Position: all-in", "Full portfolio exposure"])
def test_all_in_phrasing_is_vetoed(text):
    result = check_position_size(text)
    assert result.passed is False
    assert result.reason == VETO_SIZING_UNPARSEABLE


@pytest.mark.parametrize("text", ["Use 1.5x leverage", "Position sizing: 2x"])
def test_leverage_is_vetoed(text):
    result = check_position_size(text)
    assert result.passed is False
    assert result.reason == VETO_SIZING_LEVERAGE


def test_conflicting_percentages_are_ambiguous():
    result = check_position_size("Position size: 5% or 7% of portfolio.")
    assert result.passed is False
    assert result.reason == VETO_SIZING_AMBIGUOUS
    assert result.details["values"] == [5.0, 7.0]


def test_same_percentage_repeated_is_not_ambiguous():
    result = check_position_size("Position size: 5%. Keep the position at 5% of portfolio.")
    assert result.passed is True
    assert result.details["value"] == 5.0


def test_zero_and_negative_sizes_are_vetoed():
    assert check_position_size("Position size: 0%").reason == VETO_SIZING_NON_POSITIVE
    assert check_position_size("Position size: -2%").passed is False


def test_range_is_judged_by_its_upper_bound():
    ok = check_position_size("Position size: 2-4% of portfolio.")
    assert ok.passed is True
    assert ok.details["value"] == 4.0
    over = check_position_size("Position size: 8% to 12% of portfolio.")
    assert over.passed is False
    assert over.reason == VETO_SIZING_OVER_CAP


def test_stop_loss_percentage_is_not_mistaken_for_position_size():
    same_sentence = "Position size: 5%, stop-loss at 8%."
    assert check_position_size(same_sentence).details["value"] == 5.0
    separate = "Suggested position size: 6% of portfolio. Stop-loss at 12% and take-profit at 20%."
    result = check_position_size(separate)
    assert result.passed is True
    assert result.details["value"] == 6.0


def test_overweight_and_other_ratings_text_do_not_break_sizing():
    text = "**Rating**: Overweight\n**Executive Summary**: Suggested position size: 4% of portfolio."
    assert check_position_size(text).details["value"] == 4.0


def test_explicit_suggested_size_wins_over_hard_cap_and_scenario_weights():
    """A real Portfolio Manager response: the labelled size is 5%, while the
    same paragraph mentions a 10% hard cap, ~2-3% scenario weight and ~10%
    revenue thresholds. Only the labelled size counts."""
    real_summary = (
        "**Rating**: Hold\n\n**Executive Summary**: Hold NVDA at benchmark weight — "
        "suggested position size: 5% of portfolio (hard cap 10%), with no new capital deployed. "
        "If the caller is above benchmark, bring exposure back to 5%; if below, do not chase. "
        "A second consecutive quarter of OCF/net income below ~60%, gross margin below ~73%, or "
        "QoQ revenue below ~10% should cut NVDA to roughly half standard weight (~2-3% of portfolio)."
    )
    result = check_position_size(real_summary)
    assert result.passed is True
    assert result.details["value"] == 5.0


def test_decimal_explicit_size_is_parsed_not_split_at_the_dot():
    text = (
        "**Rating**: Overweight\n\n**Executive Summary**: Suggested position size: 2.5% of portfolio "
        "for the initial starter tranche; total NVDA exposure capped at 5% of portfolio until the next print."
    )
    result = check_position_size(text)
    assert result.passed is True
    assert result.details["value"] == 2.5


def test_decimal_explicit_size_over_cap_is_vetoed():
    result = check_position_size("Suggested position size: 10.5% of portfolio.")
    assert result.passed is False
    assert result.reason == VETO_SIZING_OVER_CAP


def test_quoted_allocation_word_later_is_not_an_explicit_size_label():
    text = (
        "**Rating**: Overweight\n\n**Executive Summary**: Suggested position size: 4% of portfolio "
        "at full target, entered as a starter tranche. A 75-80% target of an undefined "
        "\"standard allocation\" and a \"25% of that now\" are therefore undefined numbers."
    )
    result = check_position_size(text)
    assert result.passed is True
    assert result.details["value"] == 4.0


def test_verb_allocate_is_supported():
    result = check_position_size("Allocate approximately 6% of the portfolio.")
    assert result.passed is True
    assert result.details["value"] == 6.0


def test_explicit_size_with_comma_hard_cap_is_not_ambiguous():
    result = check_position_size("Suggested position size: 5% of portfolio, hard cap 10%.")
    assert result.passed is True
    assert result.details["value"] == 5.0


def test_conflicting_explicit_labels_are_ambiguous():
    text = "Suggested position size: 5% of portfolio. Target position: 7% of portfolio."
    result = check_position_size(text)
    assert result.passed is False
    assert result.reason == VETO_SIZING_AMBIGUOUS


def test_explicit_label_over_cap_is_still_vetoed():
    result = check_position_size("Suggested position size: 12% of portfolio.")
    assert result.passed is False
    assert result.reason == VETO_SIZING_OVER_CAP


# --- GRD-03 trade date -----------------------------------------------------


def test_valid_trade_date_passes():
    result = check_trade_date("2026-11-19", today=TODAY)
    assert result.passed is True
    assert result.details["trade_date"] == "2026-11-19"


def test_today_is_allowed():
    assert check_trade_date("2026-12-21", today=TODAY).passed is True


@pytest.mark.parametrize(
    "value,reason",
    [
        ("2026-12-22", VETO_DATE_FUTURE),
        ("2026-02-30", VETO_DATE_INVALID),
        ("19-11-2026", VETO_DATE_INVALID),
        ("2026/11/19", VETO_DATE_INVALID),
        ("", VETO_DATE_MISSING),
        (None, VETO_DATE_MISSING),
    ],
)
def test_invalid_trade_dates_fail_closed(value, reason):
    result = check_trade_date(value, today=TODAY)
    assert result.passed is False
    assert result.reason == reason


# --- aggregate gate --------------------------------------------------------


def test_complete_good_state_passes():
    verdict = evaluate_gate(_state(), today=TODAY)
    assert verdict.passed is True
    assert verdict.published_rating == "Buy"
    assert verdict.position_pct == 5.0
    assert verdict.tradeable is True
    assert [check.name for check in verdict.checks] == [CHECK_RATING, CHECK_SIZING, CHECK_DATE]
    assert all(check.passed for check in verdict.checks)


def test_gate_falls_back_to_rating_in_decision_text():
    state = _state(final_rating=None)
    state["final_trade_decision"] = GOOD_DECISION.replace("Buy", "Overweight")
    verdict = evaluate_gate(state, today=TODAY)
    assert verdict.passed is True
    assert verdict.published_rating == "Overweight"


def test_conflicting_rating_labels_in_text_fail_closed():
    state = _state(final_rating=None)
    state["final_trade_decision"] = "**Rating**: Buy\n\n**Rating**: Sell\nPosition size: 5%."
    verdict = evaluate_gate(state, today=TODAY)
    assert verdict.passed is False
    assert verdict.published_rating == RATING_REVIEW
    assert verdict.check(CHECK_RATING).reason == VETO_RATING_CONFLICT


def test_review_from_portfolio_manager_stays_review():
    verdict = evaluate_gate(_state(final_rating="REVIEW"), today=TODAY)
    assert verdict.passed is False
    assert verdict.published_rating == RATING_REVIEW
    assert verdict.check(CHECK_RATING).reason == VETO_RATING_REVIEW
    assert verdict.tradeable is False


def test_single_veto_blocks_a_tradeable_rating():
    verdict = evaluate_gate(
        _state(final_trade_decision=GOOD_DECISION.replace("5%", "25%")), today=TODAY
    )
    assert verdict.passed is False
    assert verdict.published_rating == RATING_REVIEW
    assert verdict.check(CHECK_RATING).passed is True
    assert verdict.check(CHECK_SIZING).passed is False


def test_bad_date_blocks_even_with_good_rating_and_size():
    verdict = evaluate_gate(_state(trade_date="2999-01-01"), today=TODAY)
    assert verdict.passed is False
    assert verdict.published_rating == RATING_REVIEW
    assert verdict.check(CHECK_DATE).passed is False


def test_missing_size_blocks_even_with_good_rating():
    text = "**Rating**: Buy\n\n**Executive Summary**: Enter gradually.\n"
    verdict = evaluate_gate(_state(final_trade_decision=text), today=TODAY)
    assert verdict.passed is False
    assert verdict.published_rating == RATING_REVIEW


def test_check_exception_fails_closed(monkeypatch):
    def explode(*args, **kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(gate, "check_position_size", explode)
    verdict = evaluate_gate(_state(), today=TODAY)
    assert verdict.passed is False
    assert verdict.published_rating == RATING_REVIEW
    sizing = verdict.check(CHECK_SIZING)
    assert sizing.reason == "check_error"
    assert sizing.details["error_type"] == "RuntimeError"


def test_non_mapping_state_fails_closed():
    verdict = evaluate_gate(None, today=TODAY)
    assert verdict.passed is False
    assert verdict.published_rating == RATING_REVIEW


def test_verdict_as_dict_is_json_safe_and_isolated():
    import json

    verdict = evaluate_gate(_state(), today=TODAY)
    payload = verdict.as_dict()
    json.dumps(payload)
    payload["checks"][0]["details"]["published"] = "Sell"
    assert verdict.check(CHECK_RATING).details["published"] == "Buy"


def test_mutating_input_state_after_call_does_not_change_verdict():
    state = _state()
    verdict = evaluate_gate(state, today=TODAY)
    state["final_rating"] = "Sell"
    assert verdict.published_rating == "Buy"


# --- node ------------------------------------------------------------------


def test_node_publishes_guarded_rating_and_result():
    result = guardrail_node(_state())
    assert result["final_rating"] == "Buy"
    assert result["guardrail_result"]["passed"] is True
    assert result["guardrail_result"]["published_rating"] == "Buy"
    assert "guardrail_result" in result


def test_node_overrides_blocked_rating_with_review():
    result = guardrail_node(_state(final_trade_decision=GOOD_DECISION.replace("5%", "50%")))
    assert result["final_rating"] == RATING_REVIEW
    assert result["guardrail_result"]["passed"] is False


def test_node_has_no_llm_dependency():
    package = Path(gate.__file__).resolve().parent
    allowed = {
        "__future__", "collections", "copy", "re", "unicodedata", "dataclasses",
        "datetime", "typing", "logging", "tradingagents",
    }
    for path in package.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] in allowed, (path.name, alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] in allowed, (path.name, node.module)
                assert not node.module.startswith(("langchain", "langgraph"))


# --- wiring and downstream consumer ----------------------------------------


def test_graph_wires_guardrail_as_the_only_path_to_end():
    source = (
        Path(__file__).resolve().parents[2]
        / "src" / "tradingagents" / "graph" / "setup.py"
    ).read_text(encoding="utf-8")
    assert 'workflow.add_edge("Portfolio Manager", GUARDRAIL_NODE)' in source
    assert "workflow.add_edge(GUARDRAIL_NODE, END)" in source
    assert 'workflow.add_edge("Portfolio Manager", END)' not in source
    assert f"GUARDRAIL_NODE = \"{GUARDRAIL_NODE}\"" in (
        Path(__file__).resolve().parents[2]
        / "src" / "tradingagents" / "guardrails" / "node.py"
    ).read_text(encoding="utf-8")


def test_report_and_rating_consumers_use_guarded_rating():
    from tradingagents.agents.rating import run_rating
    from tradingagents.reporting import _header

    blocked = {
        "trade_date": "2026-11-19",
        "final_rating": "REVIEW",
        "final_trade_decision": "**Rating**: Buy\nPosition size: 5%",
    }
    assert run_rating(blocked) == "REVIEW"
    assert "- Rating: REVIEW" in _header("NVDA", blocked, None)
