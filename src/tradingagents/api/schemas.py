"""Request and response contracts for the analysis API."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from tradingagents.dataflows.symbols import normalize_symbol, safe_ticker_component

ALLOWED_ANALYSTS: tuple[str, ...] = ("market", "social", "news", "fundamentals")


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    ticker: str = Field(min_length=1, max_length=32, description="Instrument symbol, e.g. NVDA")
    trade_date: str = Field(description="Analysis trade date in YYYY-MM-DD format")
    analysts: list[str] = Field(default_factory=lambda: ["market", "news"], min_length=1, max_length=4)
    portfolio: dict | None = Field(default=None, description="Optional broker-neutral portfolio context")

    @field_validator("ticker")
    @classmethod
    def _safe_ticker(cls, value: str) -> str:
        safe_ticker_component(value)
        return normalize_symbol(value)

    @field_validator("trade_date")
    @classmethod
    def _valid_date(cls, value: str) -> str:
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("trade_date must be in YYYY-MM-DD format") from exc
        if parsed.strftime("%Y-%m-%d") != value:
            raise ValueError("trade_date must be in YYYY-MM-DD format")
        if parsed > date.today():
            raise ValueError("trade_date cannot be in the future")
        return value

    @field_validator("analysts")
    @classmethod
    def _valid_analysts(cls, value: list[str]) -> list[str]:
        seen: list[str] = []
        for item in value:
            key = item.strip().lower()
            if key not in ALLOWED_ANALYSTS:
                raise ValueError(f"analyst must be one of: {', '.join(ALLOWED_ANALYSTS)}")
            if key not in seen:
                seen.append(key)
        if not seen:
            raise ValueError("at least one analyst is required")
        return seen


class JobStatus(StrEnum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"


class AnalysisResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: str
    decision: str
    executive_summary: str | None = None
    guard_passed: bool | None = None
    usage: dict | None = None


class JobView(BaseModel):
    id: str
    status: JobStatus
    ticker: str
    trade_date: str
    analysts: list[str]
    created_at: datetime
    updated_at: datetime
    result: AnalysisResult | None = None
    error: str | None = None
