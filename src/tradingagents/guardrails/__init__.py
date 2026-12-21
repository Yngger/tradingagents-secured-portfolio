"""Deterministic guardrails for final trading decisions.

The package is plain standard-library code: no model calls, no network and no
third-party imports. ``gate`` holds the rules and ``node`` plugs the gate into
the analysis graph as its final node.
"""

from tradingagents.guardrails.gate import (
    CANONICAL_RATINGS,
    MAX_POSITION_PCT,
    RATING_REVIEW,
    RULE_VERSION,
    TRADEABLE_RATINGS,
    CheckResult,
    GateVerdict,
    evaluate_gate,
)
from tradingagents.guardrails.node import GUARDRAIL_NODE, guardrail_node

__all__ = [
    "CANONICAL_RATINGS",
    "GUARDRAIL_NODE",
    "MAX_POSITION_PCT",
    "RATING_REVIEW",
    "RULE_VERSION",
    "TRADEABLE_RATINGS",
    "CheckResult",
    "GateVerdict",
    "evaluate_gate",
    "guardrail_node",
]
