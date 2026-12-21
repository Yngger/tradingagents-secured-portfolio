"""Graph node wrapper around the deterministic guardrail gate.

The node is placed after ``Portfolio Manager`` and is the only path to ``END``.
It writes the guarded rating back to ``final_rating`` and records the full
verdict in ``guardrail_result``. It performs no model call and no I/O.
"""

from __future__ import annotations

import logging
from typing import Any

from tradingagents.guardrails.gate import evaluate_gate

logger = logging.getLogger(__name__)

GUARDRAIL_NODE = "Guardrail Gate"


def guardrail_node(state: Any) -> dict[str, Any]:
    verdict = evaluate_gate(state)
    if not verdict.passed:
        failed = [check.name for check in verdict.checks if not check.passed]
        logger.warning("guardrail gate blocked decision; failed checks: %s", failed)
    return {
        "final_rating": verdict.published_rating,
        "guardrail_result": verdict.as_dict(),
    }
