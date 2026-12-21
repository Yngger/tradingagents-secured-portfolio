from tradingagents.agents.context import (
    get_instrument_context_from_state,
    get_language_instruction,
    opponent_argument_or_opening,
    report_or_absent,
)
from tradingagents.debate.cards import (
    card_digest,
    is_converged,
    parse_idea_cards,
    stance_signature,
)

_STRUCTURED_DEBATE_INSTRUCTIONS = """
## Structured idea cards (required)

Follow Osborn's brainstorming rules: defer judgement, pursue quantity, build on the other side's ideas, and combine or improve them. Before your narrative, output one fenced ```json code block containing an array of 1-4 idea cards. Every card must have exactly these fields:
{"claim": "one-sentence proposal", "evidence": "specific evidence from the reports", "stance": "strong_bull|bull|neutral|bear|strong_bear", "uncertainty": "low|medium|high"}
Existing idea cards from earlier turns:
__CARDS__
After the JSON block, write a short argument that refers to your cards.
"""


def create_bear_researcher(llm):
    def bear_node(state) -> dict:
        investment_debate_state = state["investment_debate_state"]
        history = investment_debate_state.get("history", "")
        bear_history = investment_debate_state.get("bear_history", "")

        current_response = opponent_argument_or_opening(
            investment_debate_state.get("current_response", ""), "bull analyst"
        )
        market_research_report = report_or_absent(state["market_report"], "market")
        sentiment_report = report_or_absent(state["sentiment_report"], "sentiment")
        news_report = report_or_absent(state["news_report"], "news")
        fundamentals_report = report_or_absent(state["fundamentals_report"], "fundamentals")
        instrument_context = get_instrument_context_from_state(state)
        asset_type = state.get("asset_type", "stock")
        target_label = "stock" if asset_type == "stock" else "asset"
        fundamentals_label = (
            "Company fundamentals report"
            if asset_type == "stock"
            else "Asset fundamentals report (may be unavailable for crypto)"
        )

        debate_cards = investment_debate_state.get("cards", []) or []
        round_number = investment_debate_state["count"] // 2 + 1
        existing_bear_cards = sum(1 for card in debate_cards if card.get("side") == "bear")

        prompt = f"""You are a Bear Analyst making the case against investing in the {target_label}. Your goal is to present a well-reasoned argument emphasizing risks, challenges, and negative indicators. Leverage the provided research and data to highlight potential downsides and counter bullish arguments effectively.

Key points to focus on:

- Risks and Challenges: Highlight factors like market saturation, financial instability, or macroeconomic threats that could hinder the stock's performance.
- Competitive Weaknesses: Emphasize vulnerabilities such as weaker market positioning, declining innovation, or threats from competitors.
- Negative Indicators: Use evidence from financial data, market trends, or recent adverse news to support your position.
- Bull Counterpoints: Critically analyze the bull argument with specific data and sound reasoning, exposing weaknesses or over-optimistic assumptions.
- Engagement: Present your argument in a conversational style, directly engaging with the bull analyst's points and debating effectively rather than simply listing facts.

Resources available:

{instrument_context}
Market research report: {market_research_report}
Social media sentiment report: {sentiment_report}
Latest world affairs news: {news_report}
{fundamentals_label}: {fundamentals_report}
Conversation history of the debate: {history}
Last bull argument: {current_response}
Use this information to deliver a compelling bear argument, refute the bull's claims, and engage in a dynamic debate that demonstrates the risks and weaknesses of investing in the {target_label}.
""" + _STRUCTURED_DEBATE_INSTRUCTIONS.replace("__CARDS__", card_digest(debate_cards)) + get_language_instruction()

        response = llm.invoke(prompt)
        cards, narrative = parse_idea_cards(
            response.content,
            side="bear",
            round_number=round_number,
            existing_count=existing_bear_cards,
        )
        argument = f"Bear Analyst: {narrative or 'See structured idea cards.'}"
        all_cards = [*debate_cards, *(card.as_dict() for card in cards)]

        rounds = list(investment_debate_state.get("rounds", []) or [])
        round_cards = [card for card in all_cards if card.get("round") == round_number]
        bull_round = [card for card in round_cards if card.get("side") == "bull"]
        bear_round = [card for card in round_cards if card.get("side") == "bear"]
        rounds.append(
            {
                "round": round_number,
                "bull_signature": stance_signature(bull_round),
                "bear_signature": stance_signature(bear_round),
                "bull_card_ids": [card["card_id"] for card in bull_round],
                "bear_card_ids": [card["card_id"] for card in bear_round],
            }
        )
        converged, convergence_round = is_converged(rounds)

        new_investment_debate_state = {
            **investment_debate_state,
            "history": history + "\n" + argument,
            "bear_history": bear_history + "\n" + argument,
            "bull_history": investment_debate_state.get("bull_history", ""),
            "current_response": argument,
            "count": investment_debate_state["count"] + 1,
            "cards": all_cards,
            "rounds": rounds,
            "converged": converged,
            "convergence_rounds": convergence_round if converged else investment_debate_state.get("convergence_rounds"),
            "termination_reason": "converged" if converged else investment_debate_state.get("termination_reason", ""),
        }

        return {"investment_debate_state": new_investment_debate_state}

    return bear_node
