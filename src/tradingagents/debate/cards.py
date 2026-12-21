"""Idea cards and structural convergence for the bull/bear research debate.

The bull and bear researchers are asked to follow Osborn's brainstorming rules
(defer judgement, pursue quantity, build on others, combine and improve) and to
emit structured idea cards before their narrative:

    [{"claim": ..., "evidence": ..., "stance": ..., "uncertainty": ...}]

Each card must carry all four fields. Parsing is deterministic and rejects
malformed cards instead of inventing values. Convergence is decided from the
stance signatures of consecutive rounds: both sides must have added non-empty
cards in both rounds with the same signature. A round in which either side
produced no cards never counts as converged.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

STANCES: tuple[str, ...] = ("strong_bull", "bull", "neutral", "bear", "strong_bear")
UNCERTAINTIES: tuple[str, ...] = ("low", "medium", "high")

_STANCE_ALIASES = {
    "strong_bull": "strong_bull",
    "strong bull": "strong_bull",
    "strong_bullish": "strong_bull",
    "strongly bullish": "strong_bull",
    "bull": "bull",
    "bullish": "bull",
    "neutral": "neutral",
    "mixed": "neutral",
    "bear": "bear",
    "bearish": "bear",
    "strong_bear": "strong_bear",
    "strong bear": "strong_bear",
    "strong_bearish": "strong_bear",
    "strongly bearish": "strong_bear",
}
_UNCERTAINTY_ALIASES = {
    "low": "low",
    "medium": "medium",
    "med": "medium",
    "moderate": "medium",
    "high": "high",
}
_FENCED_BLOCK_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class IdeaCard:
    card_id: str
    side: str
    round: int
    claim: str
    evidence: str
    stance: str
    uncertainty: str

    def as_dict(self) -> dict:
        return {
            "card_id": self.card_id,
            "side": self.side,
            "round": self.round,
            "claim": self.claim,
            "evidence": self.evidence,
            "stance": self.stance,
            "uncertainty": self.uncertainty,
        }


def _candidate_json_blobs(text: str) -> list[str]:
    blobs = [match.group(1).strip() for match in _FENCED_BLOCK_RE.finditer(text)]
    if blobs:
        return blobs
    stripped = text.strip()
    if stripped.startswith(("[", "{")):
        return [stripped]
    start_array, end_array = text.find("["), text.rfind("]")
    if start_array != -1 and end_array > start_array:
        blobs.append(text[start_array : end_array + 1])
    start_obj, end_obj = text.find("{"), text.rfind("}")
    if start_obj != -1 and end_obj > start_obj:
        blobs.append(text[start_obj : end_obj + 1])
    return blobs


def _normalise_stance(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    key = " ".join(value.strip().lower().replace("-", "_").split())
    return _STANCE_ALIASES.get(key) or _STANCE_ALIASES.get(key.replace("_", " "))


def _normalise_uncertainty(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return _UNCERTAINTY_ALIASES.get(value.strip().lower())


def parse_idea_cards(
    text: str,
    *,
    side: str,
    round_number: int,
    existing_count: int = 0,
) -> tuple[list[IdeaCard], str]:
    """Parse idea cards from an LLM response; return ``(cards, narrative)``.

    The response may contain one or more fenced ``json`` blocks, a bare JSON
    array/object, or embedded JSON. Accepted shapes are a list of card objects
    or ``{"cards": [...]}``. Cards missing any required field, or with an
    unknown stance/uncertainty, are dropped; no field is ever invented.
    """
    if not isinstance(text, str):
        return [], ""
    prefix = "B" if side == "bull" else "S"
    if side not in {"bull", "bear"}:
        raise ValueError(f"side must be 'bull' or 'bear', got {side!r}")
    if round_number < 1:
        raise ValueError("round_number must be at least 1")

    raw_items: list = []
    for blob in _candidate_json_blobs(text):
        try:
            parsed = json.loads(blob)
        except (json.JSONDecodeError, ValueError):
            continue
        items = parsed.get("cards") if isinstance(parsed, dict) else parsed
        if isinstance(items, list) and items and isinstance(items[0], dict):
            raw_items = items
            break

    cards: list[IdeaCard] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        claim = item.get("claim")
        evidence = item.get("evidence")
        stance = _normalise_stance(item.get("stance"))
        uncertainty = _normalise_uncertainty(item.get("uncertainty"))
        if not all(isinstance(value, str) and value.strip() for value in (claim, evidence)):
            continue
        if stance is None or uncertainty is None:
            continue
        position = existing_count + len(cards) + 1
        cards.append(
            IdeaCard(
                card_id=f"{prefix}{round_number}-{position}",
                side=side,
                round=round_number,
                claim=claim.strip(),
                evidence=evidence.strip(),
                stance=stance,
                uncertainty=uncertainty,
            )
        )

    narrative = _FENCED_BLOCK_RE.sub("", text)
    narrative = re.sub(r"\n{3,}", "\n\n", narrative).strip()
    return cards, narrative


def stance_signature(cards: list[dict] | list[IdeaCard]) -> list[str]:
    """Sorted stance values of the cards; an empty list when there are none."""
    values = []
    for card in cards:
        stance = card.stance if isinstance(card, IdeaCard) else card.get("stance")
        if isinstance(stance, str) and stance:
            values.append(stance)
    return sorted(values)


def is_converged(rounds: list[dict]) -> tuple[bool, int | None]:
    """Whether the latest round matches the previous one on both sides.

    Returns ``(converged, convergence_round)``. Both rounds must carry non-empty
    stance signatures for both sides, so missing structured output can never be
    mistaken for agreement.
    """
    if not isinstance(rounds, list) or len(rounds) < 2:
        return False, None
    previous, current = rounds[-2], rounds[-1]
    try:
        for side in ("bull", "bear"):
            previous_sig = previous.get(f"{side}_signature") or []
            current_sig = current.get(f"{side}_signature") or []
            if not previous_sig or not current_sig:
                return False, None
            if previous_sig != current_sig:
                return False, None
        return True, int(current.get("round"))
    except (TypeError, ValueError):
        return False, None


def card_digest(cards: list[dict]) -> str:
    """Render cards for the Research Manager prompt, one line per card."""
    lines = []
    for card in cards or []:
        lines.append(
            f"[{card['card_id']}] ({card['side']} r{card['round']}, "
            f"stance={card['stance']}, uncertainty={card['uncertainty']}): "
            f"{card['claim']} | evidence: {card['evidence']}"
        )
    return "\n".join(lines) if lines else "(no structured idea cards submitted)"
