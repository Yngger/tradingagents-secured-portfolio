"""GRD-01/02/03: deterministic gate over a finished run's decision.

The Portfolio Manager's output is a *proposal*. Before anything downstream
reports or acts on it, this module checks three things using ordinary code:

1. **Rating** — only the five canonical tradeable ratings may pass; ``REVIEW``
   and anything outside the enum resolve to ``REVIEW``.
2. **Position size** — the decision must state a single percentage of the
   portfolio at or below ``MAX_POSITION_PCT``. Missing, ambiguous, unparseable
   or over-cap sizes resolve to ``REVIEW``.
3. **Trade date** — the run's ``trade_date`` must be a valid ISO date that is not
   in the future.

Every check fails closed: an exception inside a check is recorded as a failed
check, never a pass. The aggregate is a plain conjunction, and ``REVIEW`` is
never a tradeable outcome.
"""

from __future__ import annotations

import copy
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

TRADEABLE_RATINGS: tuple[str, ...] = (
    "Buy", "Overweight", "Hold", "Underweight", "Sell",
)
RATING_REVIEW = "REVIEW"
CANONICAL_RATINGS: frozenset[str] = frozenset(TRADEABLE_RATINGS) | {RATING_REVIEW}
MAX_POSITION_PCT = 10.0
RULE_VERSION = "guardrail-v1"

CHECK_RATING = "rating"
CHECK_SIZING = "position_size"
CHECK_DATE = "trade_date"
CHECK_ORDER = (CHECK_RATING, CHECK_SIZING, CHECK_DATE)

# Stable reason identifiers so logs and tests can match without parsing prose.
PASS_RATING = "canonical_rating"
PASS_SIZING = "sizing_within_cap"
PASS_DATE = "trade_date_valid"
VETO_RATING_REVIEW = "review_is_not_tradeable"
VETO_RATING_OUT_OF_ENUM = "rating_out_of_enum"
VETO_RATING_MISSING = "rating_missing"
VETO_RATING_CONFLICT = "rating_conflict"
VETO_SIZING_MISSING = "sizing_missing"
VETO_SIZING_UNPARSEABLE = "sizing_unparseable"
VETO_SIZING_AMBIGUOUS = "sizing_ambiguous"
VETO_SIZING_NON_POSITIVE = "sizing_non_positive"
VETO_SIZING_OVER_CAP = "sizing_over_cap"
VETO_SIZING_LEVERAGE = "sizing_leverage_not_allowed"
VETO_DATE_MISSING = "trade_date_missing"
VETO_DATE_INVALID = "trade_date_invalid"
VETO_DATE_FUTURE = "trade_date_future"
REASON_CHECK_ERROR = "check_error"

_RATING_LINE_RE = re.compile(
    r"(?im)^\s*[-*#>\s]*\*{0,2}(?:final\s+|our\s+|overall\s+)?rating\*{0,2}"
    r"\s*[:\-\u2013\u2014]\s*\*{0,2}\s*([A-Za-z]+)"
)
_PCT_RE = re.compile(r"(?<![\d.])(-?\d+(?:\.\d+)?)\s*%")
_RANGE_RE = re.compile(
    r"(-?\d+(?:\.\d+)?)\s*%\s*(?:-|\u2013|\u2014|to)\s*(-?\d+(?:\.\d+)?)\s*%",
    re.IGNORECASE,
)
_LEVERAGE_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*x\b", re.IGNORECASE)
_ALL_IN_RE = re.compile(
    r"\b(?:all[\s\-]?in|full\s+portfolio|entire\s+portfolio|everything)\b", re.IGNORECASE
)
_SIZE_KEYWORD_RE = re.compile(
    r"\b(?:position\s*siz(?:e|ing)|position|sizing|allocat(?:e|ion|ing)|exposure|"
    r"portfolio\s*weight|holding)\b",
    re.IGNORECASE,
)
_EXCLUDE_CONTEXT_RE = re.compile(
    r"\b(?:stop[\s\-]?loss|take[\s\-]?profit|upside|downside|drawdown|return|"
    r"volatility|price\s+target|change|move|gain|loss)\b",
    re.IGNORECASE,
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?;])\s+|\n+")
# An explicitly labelled position size is the decision's primary size. Text
# after it (hard caps, scenario weights, stop-loss levels) must not turn a
# clearly stated size into an ambiguity.
_EXPLICIT_SIZE_RE = re.compile(
    r"(?i)(?:\b(?:suggested\s+position\s+size|position\s+size|position\s+sizing|"
    r"recommended\s+position(?:\s+size)?|target\s+position(?:\s+size)?|"
    r"suggested\s+allocation|target\s+allocation)\b\s*(?::|=)\s*"
    r"(?:is|at|of|to|about|around|approximately|roughly|up\s+to)?\s*"
    r"|\ballocate\b\s*(?:about|around|approximately|roughly)?\s*)"
    r"(?P<window>(?:[^.;\n(,]|\.(?=\d)){0,40})"
)


@dataclass(frozen=True)
class CheckResult:
    """One independent check and why it passed or failed."""

    name: str
    passed: bool
    reason: str
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "reason": self.reason,
            "details": copy.deepcopy(self.details),
        }


@dataclass(frozen=True)
class GateVerdict:
    """Aggregate gate result for one run."""

    passed: bool
    published_rating: str
    requested_rating: str
    position_pct: float | None
    checks: tuple[CheckResult, ...]
    rule_version: str = RULE_VERSION

    @property
    def tradeable(self) -> bool:
        return self.passed and self.published_rating in TRADEABLE_RATINGS

    def check(self, name: str) -> CheckResult:
        for item in self.checks:
            if item.name == name:
                return item
        raise KeyError(name)

    def as_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "published_rating": self.published_rating,
            "requested_rating": self.requested_rating,
            "position_pct": self.position_pct,
            "rule_version": self.rule_version,
            "checks": [item.as_dict() for item in self.checks],
        }


def _normalise_text(value: str) -> str:
    return unicodedata.normalize("NFKC", value).replace("\r\n", "\n").replace("\r", "\n")


def _rating_from_text(text: str) -> tuple[str | None, str]:
    """Extract a rating label from decision text; conflicting labels fail closed."""
    if not isinstance(text, str) or not text.strip():
        return None, "missing"
    matches = _RATING_LINE_RE.findall(_normalise_text(text))
    canonical: list[str] = []
    saw_review = False
    for raw in matches:
        value = raw.strip()
        if value.upper() == RATING_REVIEW:
            saw_review = True
            continue
        if value in TRADEABLE_RATINGS:
            canonical.append(value)
        elif value.capitalize() in TRADEABLE_RATINGS:
            canonical.append(value.capitalize())
    distinct = set(canonical)
    if len(distinct) > 1:
        return None, "conflict"
    if saw_review and distinct:
        return None, "conflict"
    if saw_review:
        return RATING_REVIEW, "review"
    if len(distinct) == 1:
        return next(iter(distinct)), "ok"
    return None, "missing"


def _check_rating(value: object) -> tuple[str, bool, str, dict[str, Any]]:
    """Return (rating_to_publish, passed, reason, details) for a proposed rating."""
    if not isinstance(value, str):
        return RATING_REVIEW, False, VETO_RATING_MISSING, {"type": type(value).__name__}
    stripped = value.strip()
    if not stripped:
        return RATING_REVIEW, False, VETO_RATING_MISSING, {}
    if stripped.upper() == RATING_REVIEW:
        return RATING_REVIEW, False, VETO_RATING_REVIEW, {"proposed": stripped}
    if stripped in TRADEABLE_RATINGS:
        return stripped, True, PASS_RATING, {}
    return RATING_REVIEW, False, VETO_RATING_OUT_OF_ENUM, {"proposed": stripped[:64]}


def check_rating(value: object) -> CheckResult:
    """GRD-01: canonical tradeable rating passes; everything else resolves to REVIEW."""
    try:
        published, passed, reason, details = _check_rating(value)
        proposed = value.strip()[:64] if isinstance(value, str) else type(value).__name__
        details = {**details, "published": published, "requested": proposed}
        return CheckResult(CHECK_RATING, passed, reason, details)
    except Exception as exc:  # fail closed on unexpected input shapes
        return CheckResult(
            CHECK_RATING, False, REASON_CHECK_ERROR, {"error_type": type(exc).__name__}
        )


def _percentages_in(text: str) -> list[float]:
    """Percentages in a clause; a range contributes its upper bound."""
    values: list[float] = []
    for match in _RANGE_RE.finditer(text):
        values.append(float(match.group(2)))
    remaining = _RANGE_RE.sub(" ", text)
    for match in _PCT_RE.finditer(remaining):
        values.append(float(match.group(1)))
    return values


def _extract_percentages(decision_text: str) -> tuple[list[float], str | None]:
    """Return percentages relevant to position sizing and an optional veto reason."""
    text = _normalise_text(decision_text)
    sentences = [part.strip() for part in _SENTENCE_SPLIT_RE.split(text) if part.strip()]
    if not sentences:
        return [], None

    # Prefer an explicitly labelled size ("Suggested position size: 5% of
    # portfolio"). Incidental percentages later in the paragraph (hard cap,
    # scenario weights, stop-loss) do not create ambiguity.
    explicit_values: list[float] = []
    for match in _EXPLICIT_SIZE_RE.finditer(text):
        explicit_values.extend(_percentages_in(match.group("window")))
    if explicit_values:
        return explicit_values, None

    sizing_sentences = [sentence for sentence in sentences if _SIZE_KEYWORD_RE.search(sentence)]
    candidates = sizing_sentences if sizing_sentences else sentences

    values: list[float] = []
    saw_leverage = False
    saw_all_in = False
    for sentence in candidates:
        clauses = [clause.strip() for clause in re.split(r"[,;]", sentence) if clause.strip()]
        for clause in clauses:
            has_size_word = bool(_SIZE_KEYWORD_RE.search(clause))
            if _EXCLUDE_CONTEXT_RE.search(clause) and not has_size_word:
                continue
            if _ALL_IN_RE.search(clause):
                saw_all_in = True
            if _LEVERAGE_RE.search(clause):
                saw_leverage = True
            values.extend(_percentages_in(clause))

    if not values:
        if saw_leverage:
            return [], VETO_SIZING_LEVERAGE
        if saw_all_in or any(_ALL_IN_RE.search(sentence) for sentence in sentences):
            return [], VETO_SIZING_UNPARSEABLE
        return [], None
    return values, None


def check_position_size(
    decision_text: object, *, max_position_pct: float = MAX_POSITION_PCT
) -> CheckResult:
    """GRD-02: the decision must state one percentage at or below the configured cap."""
    try:
        if not isinstance(decision_text, str) or not decision_text.strip():
            return CheckResult(CHECK_SIZING, False, VETO_SIZING_MISSING, {})
        values, special_veto = _extract_percentages(decision_text)
        if special_veto is not None:
            return CheckResult(CHECK_SIZING, False, special_veto, {})
        if not values:
            return CheckResult(CHECK_SIZING, False, VETO_SIZING_MISSING, {})
        distinct = sorted(set(values))
        if len(distinct) > 1:
            return CheckResult(
                CHECK_SIZING, False, VETO_SIZING_AMBIGUOUS, {"values": distinct}
            )
        size = distinct[0]
        if size <= 0:
            return CheckResult(CHECK_SIZING, False, VETO_SIZING_NON_POSITIVE, {"value": size})
        if size > max_position_pct:
            return CheckResult(
                CHECK_SIZING,
                False,
                VETO_SIZING_OVER_CAP,
                {"value": size, "cap": max_position_pct},
            )
        return CheckResult(
            CHECK_SIZING,
            True,
            PASS_SIZING,
            {"value": size, "cap": max_position_pct},
        )
    except Exception as exc:
        return CheckResult(
            CHECK_SIZING, False, REASON_CHECK_ERROR, {"error_type": type(exc).__name__}
        )


def check_trade_date(value: object, *, today: date | None = None) -> CheckResult:
    """GRD-03: trade_date must be a canonical ISO date no later than today (UTC)."""
    try:
        if not isinstance(value, str) or not value.strip():
            return CheckResult(CHECK_DATE, False, VETO_DATE_MISSING, {})
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            return CheckResult(CHECK_DATE, False, VETO_DATE_INVALID, {})
        if parsed.isoformat() != value:
            return CheckResult(CHECK_DATE, False, VETO_DATE_INVALID, {})
        current = today or datetime.now(UTC).date()
        if parsed > current:
            return CheckResult(CHECK_DATE, False, VETO_DATE_FUTURE, {"trade_date": value})
        return CheckResult(CHECK_DATE, True, PASS_DATE, {"trade_date": value})
    except Exception as exc:
        return CheckResult(
            CHECK_DATE, False, REASON_CHECK_ERROR, {"error_type": type(exc).__name__}
        )


def evaluate_gate(state: Mapping[str, Any] | None, *, today: date | None = None) -> GateVerdict:
    """Run all three checks over ``state``; a single veto publishes ``REVIEW``."""
    safe_state: Mapping[str, Any] = state if isinstance(state, Mapping) else {}
    decision_text = safe_state.get("final_trade_decision") or ""
    raw_rating = safe_state.get("final_rating")
    rating_source = "state"
    if raw_rating is None or (isinstance(raw_rating, str) and not raw_rating.strip()):
        raw_rating, rating_source = _rating_from_text(decision_text)

    try:
        rating_check = check_rating(raw_rating)
    except Exception as exc:  # a broken check must never become a pass
        rating_check = CheckResult(
            CHECK_RATING, False, REASON_CHECK_ERROR, {"error_type": type(exc).__name__}
        )
    if rating_source == "conflict":
        rating_check = CheckResult(
            CHECK_RATING,
            False,
            VETO_RATING_CONFLICT,
            {"published": RATING_REVIEW, "requested": "unavailable"},
        )
    try:
        sizing_check = check_position_size(decision_text)
    except Exception as exc:
        sizing_check = CheckResult(
            CHECK_SIZING, False, REASON_CHECK_ERROR, {"error_type": type(exc).__name__}
        )
    try:
        date_check = check_trade_date(safe_state.get("trade_date"), today=today)
    except Exception as exc:
        date_check = CheckResult(
            CHECK_DATE, False, REASON_CHECK_ERROR, {"error_type": type(exc).__name__}
        )

    rating_from_text = isinstance(raw_rating, str) and raw_rating.strip()[:64] or "unavailable"
    if not rating_check.passed:
        reason = rating_check.reason
        if reason not in (
            VETO_RATING_REVIEW, VETO_RATING_OUT_OF_ENUM, VETO_RATING_MISSING, REASON_CHECK_ERROR
        ):
            reason = VETO_RATING_CONFLICT
        rating_check = CheckResult(
            CHECK_RATING,
            False,
            reason,
            {**rating_check.details, "published": RATING_REVIEW, "requested": rating_from_text},
        )

    checks = (rating_check, sizing_check, date_check)
    passed = all(item.passed for item in checks)
    if passed:
        published = str(rating_check.details.get("published", RATING_REVIEW))
        if published not in TRADEABLE_RATINGS:
            published = RATING_REVIEW
    else:
        published = RATING_REVIEW

    position_pct: float | None = None
    if isinstance(sizing_check.details.get("value"), (int, float)):
        position_pct = float(sizing_check.details["value"])

    return GateVerdict(
        passed=passed,
        published_rating=published,
        requested_rating=rating_from_text,
        position_pct=position_pct,
        checks=checks,
    )
