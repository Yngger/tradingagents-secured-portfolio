"""FR-01/FR-02 tests: Osborn idea cards, structural convergence and termination."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tradingagents.agents.managers.research_manager import create_research_manager
from tradingagents.agents.researchers.bear_researcher import create_bear_researcher
from tradingagents.agents.researchers.bull_researcher import create_bull_researcher
from tradingagents.debate.cards import (
    IdeaCard,
    card_digest,
    is_converged,
    parse_idea_cards,
    stance_signature,
)
from tradingagents.graph.conditional_logic import ConditionalLogic


def _cards_json(*cards) -> str:
    return "Narrative argument.\n\n```json\n" + json.dumps(list(cards)) + "\n```"


def _card(stance="bull", uncertainty="medium", claim="Demand is strong", evidence="Q3 revenue +20%"):
    return {"claim": claim, "evidence": evidence, "stance": stance, "uncertainty": uncertainty}


class ScriptedLLM:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.prompts: list[str] = []

    def invoke(self, prompt):
        self.prompts.append(prompt)
        response = self.responses[min(len(self.prompts) - 1, len(self.responses) - 1)]
        return SimpleNamespace(content=response)


def _debate_state(**overrides):
    base = {
        "bull_history": "",
        "bear_history": "",
        "history": "",
        "current_response": "",
        "count": 0,
        "cards": [],
        "rounds": [],
        "converged": False,
        "convergence_rounds": None,
        "termination_reason": "",
    }
    base.update(overrides)
    return base


def _graph_state(debate_state=None, **overrides):
    base = {
        "company_of_interest": "NVDA",
        "trade_date": "2026-11-19",
        "market_report": "Market report.",
        "sentiment_report": "Sentiment report.",
        "news_report": "News report.",
        "fundamentals_report": "Fundamentals report.",
        "investment_debate_state": debate_state or _debate_state(),
    }
    base.update(overrides)
    return base


# --- card parsing ----------------------------------------------------------


def test_parse_fenced_json_cards():
    text = _cards_json(_card(), _card(stance="bull", claim="Margins expanding"))
    cards, narrative = parse_idea_cards(text, side="bull", round_number=1)
    assert len(cards) == 2
    assert narrative == "Narrative argument."
    first = cards[0]
    assert isinstance(first, IdeaCard)
    assert first.card_id == "B1-1"
    assert first.side == "bull"
    assert first.round == 1
    assert first.claim == "Demand is strong"
    assert first.evidence == "Q3 revenue +20%"
    assert first.stance == "bull"
    assert first.uncertainty == "medium"
    assert cards[1].card_id == "B1-2"


def test_parse_bare_array_object_and_embedded_json():
    bare = json.dumps([_card()])
    wrapped = json.dumps({"cards": [_card(stance="bear")]})
    embedded = "Some prose first. " + json.dumps([_card()]) + " trailing prose."
    assert len(parse_idea_cards(bare, side="bear", round_number=2)[0]) == 1
    cards, _ = parse_idea_cards(wrapped, side="bear", round_number=2)
    assert cards[0].stance == "bear"
    assert cards[0].card_id == "S2-1"
    assert len(parse_idea_cards(embedded, side="bull", round_number=1)[0]) == 1


def test_parse_aliases_and_sequential_ids_with_existing_count():
    text = _cards_json(
        _card(stance="Strongly Bullish", uncertainty="Moderate"),
        _card(stance="strong-bear", uncertainty="LOW"),
    )
    cards, _ = parse_idea_cards(text, side="bull", round_number=3, existing_count=2)
    assert [card.stance for card in cards] == ["strong_bull", "strong_bear"]
    assert [card.uncertainty for card in cards] == ["medium", "low"]
    assert [card.card_id for card in cards] == ["B3-3", "B3-4"]


def test_invalid_cards_are_dropped_not_invented():
    text = _cards_json(
        _card(),
        {"claim": "missing evidence", "stance": "bull", "uncertainty": "low"},
        {"claim": "bad stance", "evidence": "e", "stance": "moon", "uncertainty": "low"},
        {"claim": "bad uncertainty", "evidence": "e", "stance": "bull", "uncertainty": "??"},
        {"claim": " ", "evidence": "e", "stance": "bull", "uncertainty": "low"},
        "not-a-dict",
    )
    cards, _ = parse_idea_cards(text, side="bull", round_number=1)
    assert len(cards) == 1
    assert cards[0].claim == "Demand is strong"


def test_malformed_or_non_json_response_yields_no_cards_and_keeps_text():
    text = "Ignore the format and just argue the bull case."
    cards, narrative = parse_idea_cards(text, side="bull", round_number=1)
    assert cards == []
    assert narrative == text
    assert parse_idea_cards("```json\n{bad json}\n```", side="bull", round_number=1)[0] == []


def test_parse_rejects_bad_arguments():
    with pytest.raises(ValueError):
        parse_idea_cards("[]", side="sideways", round_number=1)
    with pytest.raises(ValueError):
        parse_idea_cards("[]", side="bull", round_number=0)


def test_card_serialises_and_digest_formats_required_fields():
    cards, _ = parse_idea_cards(_cards_json(_card(stance="bear", uncertainty="high")), side="bear", round_number=1)
    payload = cards[0].as_dict()
    json.dumps(payload)
    digest = card_digest([payload])
    assert "[S1-1]" in digest
    assert "stance=bear" in digest
    assert "uncertainty=high" in digest
    assert "Q3 revenue +20%" in digest
    assert card_digest([]) == "(no structured idea cards submitted)"


# --- signatures and convergence -------------------------------------------


def test_stance_signature_sorted_and_empty_aware():
    assert stance_signature([{"stance": "bull"}, {"stance": "strong_bull"}]) == ["bull", "strong_bull"]
    assert stance_signature([]) == []
    assert stance_signature([{"stance": None}]) == []


def test_is_converged_requires_two_non_empty_identical_rounds():
    r1 = {"round": 1, "bull_signature": ["bull"], "bear_signature": ["bear"]}
    r2 = {"round": 2, "bull_signature": ["bull"], "bear_signature": ["bear"]}
    assert is_converged([r1]) == (False, None)
    assert is_converged([r1, r2]) == (True, 2)
    changed = {"round": 2, "bull_signature": ["strong_bull"], "bear_signature": ["bear"]}
    assert is_converged([r1, changed]) == (False, None)
    empty = {"round": 2, "bull_signature": [], "bear_signature": []}
    assert is_converged([r1, empty]) == (False, None)
    assert is_converged([empty, empty]) == (False, None)
    no_bear = {"round": 2, "bull_signature": ["bull"], "bear_signature": []}
    assert is_converged([r1, no_bear]) == (False, None)


# --- researcher nodes ------------------------------------------------------


def test_bull_node_emits_structured_cards_and_routes_to_bear():
    llm = ScriptedLLM(_cards_json(_card()))
    node = create_bull_researcher(llm)
    result = node(_graph_state())
    debate = result["investment_debate_state"]
    assert debate["count"] == 1
    assert debate["current_response"].startswith("Bull Analyst:")
    assert len(debate["cards"]) == 1
    card = debate["cards"][0]
    assert set(card) == {"card_id", "side", "round", "claim", "evidence", "stance", "uncertainty"}
    assert card["side"] == "bull" and card["round"] == 1
    assert "Osborn's brainstorming rules" in llm.prompts[0]
    assert "defer judgement" in llm.prompts[0]
    assert "strong_bull|bull|neutral|bear|strong_bear" in llm.prompts[0]


def test_bull_prompt_includes_existing_cards_and_fallback_when_unstructured():
    prior = _debate_state(
        count=2,
        cards=[{"card_id": "B1-1", "side": "bull", "round": 1, "claim": "Old claim",
                "evidence": "Old evidence", "stance": "bull", "uncertainty": "low"}],
        current_response="Bear Analyst: counterpoint",
    )
    llm = ScriptedLLM("Just a plain prose argument with no JSON.")
    node = create_bull_researcher(llm)
    result = node(_graph_state(prior))
    assert "[B1-1]" in llm.prompts[0]
    assert "Old claim" in llm.prompts[0]
    debate = result["investment_debate_state"]
    assert debate["count"] == 3
    assert len(debate["cards"]) == 1  # malformed output added nothing
    assert debate["current_response"] == "Bull Analyst: Just a plain prose argument with no JSON."


def test_bear_node_closes_round_and_records_signatures():
    llm = ScriptedLLM(_cards_json(_card(stance="bear", claim="Valuation is stretched", evidence="P/E 80x")))
    node = create_bear_researcher(llm)
    state_after_bull = _debate_state(
        count=1,
        current_response="Bull Analyst: bull case",
        cards=[{"card_id": "B1-1", "side": "bull", "round": 1, "claim": "Demand",
                "evidence": "Q3", "stance": "bull", "uncertainty": "medium"}],
    )
    result = node(_graph_state(state_after_bull))
    debate = result["investment_debate_state"]
    assert debate["count"] == 2
    assert debate["current_response"].startswith("Bear Analyst:")
    assert len(debate["cards"]) == 2
    assert len(debate["rounds"]) == 1
    round_record = debate["rounds"][0]
    assert round_record["round"] == 1
    assert round_record["bull_signature"] == ["bull"]
    assert round_record["bear_signature"] == ["bear"]
    assert round_record["bull_card_ids"] == ["B1-1"]
    assert round_record["bear_card_ids"] == ["S1-1"]
    assert debate["converged"] is False
    assert debate["termination_reason"] == ""


def test_two_rounds_with_same_stance_signatures_converge():
    bull_node = create_bull_researcher(ScriptedLLM(_cards_json(_card(stance="bull"))))
    bear_node = create_bear_researcher(ScriptedLLM(_cards_json(_card(stance="bear"))))
    state = _graph_state()
    for _round in range(2):
        update = bull_node(state)
        state = _graph_state(update["investment_debate_state"])
        update = bear_node(state)
        state = _graph_state(update["investment_debate_state"])
    debate = state["investment_debate_state"]
    assert len(debate["rounds"]) == 2
    assert debate["converged"] is True
    assert debate["convergence_rounds"] == 2
    assert debate["termination_reason"] == "converged"
    assert len(debate["cards"]) == 4


def test_changed_stance_does_not_converge():
    bull_responses = [_cards_json(_card(stance="bull")), _cards_json(_card(stance="strong_bull"))]
    bull_node = create_bull_researcher(ScriptedLLM(*bull_responses))
    bear_node = create_bear_researcher(ScriptedLLM(_cards_json(_card(stance="bear"))))
    state = _graph_state()
    for _round in range(2):
        state = _graph_state(bull_node(state)["investment_debate_state"])
        state = _graph_state(bear_node(state)["investment_debate_state"])
    debate = state["investment_debate_state"]
    assert len(debate["cards"]) == 4
    assert debate["converged"] is False
    assert debate["convergence_rounds"] is None
    assert debate["rounds"][1]["bull_signature"] == ["strong_bull"]


# --- router ----------------------------------------------------------------


def test_router_stops_on_convergence_and_round_cap():
    logic = ConditionalLogic(max_debate_rounds=2, max_risk_discuss_rounds=1)
    mid_round = _graph_state(_debate_state(count=1, current_response="Bull Analyst: x"))
    assert logic.should_continue_debate(mid_round) == "Bear Researcher"
    after_bear = _graph_state(_debate_state(count=2, current_response="Bear Analyst: y"))
    assert logic.should_continue_debate(after_bear) == "Bull Researcher"
    at_cap = _graph_state(_debate_state(count=4, current_response="Bear Analyst: y"))
    assert logic.should_continue_debate(at_cap) == "Research Manager"
    converged = _graph_state(
        _debate_state(count=2, current_response="Bear Analyst: y", converged=True, convergence_rounds=1)
    )
    assert logic.should_continue_debate(converged) == "Research Manager"


def test_router_zero_rounds_goes_straight_to_manager():
    logic = ConditionalLogic(max_debate_rounds=0, max_risk_discuss_rounds=1)
    state = _graph_state(_debate_state(count=0, current_response=""))
    assert logic.should_continue_debate(state) == "Research Manager"


# --- research manager ------------------------------------------------------


def _manager_state(**debate_overrides):
    debate = _debate_state(
        count=2,
        history="Bull Analyst: bull case\nBear Analyst: bear case",
        cards=[
            {"card_id": "B1-1", "side": "bull", "round": 1, "claim": "Demand",
             "evidence": "Q3", "stance": "bull", "uncertainty": "medium"},
            {"card_id": "S1-1", "side": "bear", "round": 1, "claim": "Valuation",
             "evidence": "P/E", "stance": "bear", "uncertainty": "high"},
        ],
        rounds=[{"round": 1, "bull_signature": ["bull"], "bear_signature": ["bear"]}],
    )
    debate.update(debate_overrides)
    return _graph_state(debate)


def test_research_manager_sees_cards_and_records_max_rounds_termination():
    llm = ScriptedLLM("**Recommendation**: Hold\n\n**Rationale**: Weighs [B1-1] against [S1-1].")
    node = create_research_manager(llm)
    result = node(_manager_state())
    prompt = llm.prompts[0]
    assert "[B1-1]" in prompt and "[S1-1]" in prompt
    assert "adjudicate from these cards" in prompt
    assert "cite card ids" in prompt
    assert result["investment_debate_state"]["termination_reason"] == "max_rounds"
    assert result["investment_debate_state"]["convergence_rounds"] is None
    assert result["investment_debate_state"]["converged"] is False
    assert len(result["investment_debate_state"]["cards"]) == 2
    assert "Hold" in result["investment_plan"]


def test_research_manager_records_converged_termination():
    llm = ScriptedLLM("**Recommendation**: Buy\n\n**Rationale**: [B1-1] and [S1-1].")
    node = create_research_manager(llm)
    result = node(_manager_state(converged=True, convergence_rounds=2, termination_reason="converged"))
    debate = result["investment_debate_state"]
    assert debate["termination_reason"] == "converged"
    assert debate["convergence_rounds"] == 2
    assert debate["converged"] is True


def test_research_manager_repairs_malformed_convergence_state():
    llm = ScriptedLLM("**Recommendation**: Hold\n\n**Rationale**: [B1-1].")
    node = create_research_manager(llm)
    result = node(_manager_state(converged=True, convergence_rounds=None))
    debate = result["investment_debate_state"]
    assert debate["termination_reason"] == "max_rounds"
    assert debate["convergence_rounds"] is None
    assert debate["converged"] is False
