"""Twelve Data vendor: daily OHLCV and technical indicators.

Requires ``TWELVE_DATA_API_KEY`` (alias ``TWELVEDATA_API_KEY``). Free plans
offer a daily request quota and burst limits; rate-limit responses raise
``VendorUnavailableError`` so the router can fall back to another configured
vendor (for example the keyless Eastmoney vendor or Alpha Vantage).

Only the core stock and technical-indicator categories are implemented here:
daily time series and the indicators the analysts ask for. Fundamentals keep
using SEC EDGAR (point-in-time filings); news stays on the configured news
vendor.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta

from tradingagents.dataflows.errors import (
    NoMarketDataError,
    VendorNotConfiguredError,
    VendorUnavailableError,
)
from tradingagents.dataflows.net import get_scrubbed

API_BASE = "https://api.twelvedata.com"
REQUEST_TIMEOUT = 30

# indicator -> (Twelve Data endpoint, request params, response value field)
_INDICATORS: dict[str, tuple[str, dict[str, str | int], str]] = {
    "close_50_sma": ("sma", {"time_period": 50, "series_type": "close"}, "sma"),
    "close_200_sma": ("sma", {"time_period": 200, "series_type": "close"}, "sma"),
    "close_10_ema": ("ema", {"time_period": 10, "series_type": "close"}, "ema"),
    "macd": ("macd", {"series_type": "close"}, "macd"),
    "macds": ("macd", {"series_type": "close"}, "macd_signal"),
    "macdh": ("macd", {"series_type": "close"}, "macd_hist"),
    "rsi": ("rsi", {"time_period": 14, "series_type": "close"}, "rsi"),
    "boll": ("bbands", {"time_period": 20, "series_type": "close"}, "middle_band"),
    "boll_ub": ("bbands", {"time_period": 20, "series_type": "close"}, "upper_band"),
    "boll_lb": ("bbands", {"time_period": 20, "series_type": "close"}, "lower_band"),
    "atr": ("atr", {"time_period": 14}, "atr"),
}


def get_api_key() -> str:
    key = os.getenv("TWELVE_DATA_API_KEY") or os.getenv("TWELVEDATA_API_KEY")
    if not key:
        raise VendorNotConfiguredError(
            "Twelve Data is selected but TWELVE_DATA_API_KEY is not set."
        )
    return key


def _extract_error(payload: dict, symbol: str, secret: str = "") -> None:
    status = str(payload.get("status", "")).lower()
    if status != "error" and "values" in payload:
        return
    code = payload.get("code")
    message = str(payload.get("message") or payload.get("error") or "Twelve Data error")
    if secret:
        message = message.replace(secret, "***")
    low = message.lower()
    if code == 429 or any(token in low for token in ("limit", "credits", "requests", "rate")):
        raise VendorUnavailableError(f"Twelve Data rate limit: {message}")
    if code in (400, 404) or "symbol" in low or "not found" in low:
        raise NoMarketDataError(symbol, symbol, message)
    raise VendorUnavailableError(f"Twelve Data error: {message}")


def _request(path: str, params: dict, symbol: str) -> dict:
    key = get_api_key()
    query = {**params, "apikey": key, "format": "JSON"}
    try:
        response = get_scrubbed(
            f"{API_BASE}/{path}", params=query, timeout=REQUEST_TIMEOUT, secret=key
        )
    except Exception as exc:
        raise VendorUnavailableError(f"Twelve Data request failed: {exc}") from None
    try:
        payload = response.json()
    except ValueError:
        raise VendorUnavailableError("Twelve Data returned a non-JSON response") from None
    if not isinstance(payload, dict):
        raise VendorUnavailableError("Twelve Data returned an unexpected response shape")
    _extract_error(payload, symbol, key)
    return payload


def _validate_date(value: str, label: str) -> datetime:
    try:
        return datetime.strptime(value, "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be in YYYY-MM-DD format, got {value!r}") from None


def _positive(value: object) -> float:
    number = float(str(value).replace(",", ""))
    if number != number or number <= 0:
        raise ValueError("non-positive price")
    return number


def _volume(value: object) -> float:
    number = float(str(value or 0).replace(",", ""))
    if number != number or number < 0:
        raise ValueError("invalid volume")
    return number


def get_stock(symbol: str, start_date: str, end_date: str) -> str:
    """Daily OHLCV for ``symbol`` between inclusive dates, as CSV text."""
    start = _validate_date(start_date, "start_date")
    end = _validate_date(end_date, "end_date")
    if end < start:
        raise ValueError(f"end_date {end_date} is before start_date {start_date}")
    params = {
        "symbol": symbol,
        "interval": "1day",
        "start_date": start_date,
        "end_date": end_date,
        "order": "ASC",
        "outputsize": 5000,
    }
    payload = _request("time_series", params, symbol)
    values = payload.get("values") or []
    rows: list[tuple[str, float, float, float, float, float]] = []
    for item in values:
        try:
            day = str(item["datetime"])[:10]
            _validate_date(day, "datetime")
            if day < start_date or day > end_date:
                continue
            rows.append(
                (
                    day,
                    _positive(item["open"]),
                    _positive(item["high"]),
                    _positive(item["low"]),
                    _positive(item["close"]),
                    _volume(item.get("volume")),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    if not rows:
        raise NoMarketDataError(
            symbol, symbol, f"no daily rows between {start_date} and {end_date}"
        )
    rows.sort(key=lambda row: row[0])
    lines = ["timestamp,open,high,low,close,volume"]
    lines.extend(
        f"{day},{open_:.4f},{high:.4f},{low:.4f},{close:.4f},{volume:.0f}"
        for day, open_, high, low, close, volume in rows
    )
    return "\n".join(lines) + "\n"


def get_indicator(
    symbol: str,
    indicator: str,
    as_of_date: str,
    look_back_days: int,
    interval: str = "daily",
    time_period: int = 14,
    series_type: str = "close",
) -> str:
    """Technical-indicator window ending on ``as_of_date`` from Twelve Data."""
    if indicator not in _INDICATORS:
        raise NoMarketDataError(
            symbol,
            symbol,
            f"Twelve Data adapter does not implement indicator {indicator!r}",
        )
    endpoint, base_params, field = _INDICATORS[indicator]
    as_of = _validate_date(as_of_date, "as_of_date")
    start = (as_of - timedelta(days=max(1, look_back_days))).strftime("%Y-%m-%d")
    params: dict[str, object] = {
        "symbol": symbol,
        "interval": "1day",
        "start_date": start,
        "end_date": as_of_date,
        "outputsize": 5000,
    }
    if endpoint != "macd":
        params.update(base_params)
        if "series_type" in base_params:
            params["series_type"] = "close"
    else:
        params["series_type"] = "close"
    payload = _request(endpoint, params, symbol)
    values = payload.get("values") or []
    rows: list[tuple[str, str]] = []
    for item in values:
        day = str(item.get("datetime", ""))[:10]
        raw = item.get(field)
        if not day or raw is None:
            continue
        if day < start or day > as_of_date:
            continue
        try:
            number = float(str(raw).replace(",", ""))
            text = "N/A" if number != number else f"{number:.4f}"
        except (TypeError, ValueError):
            text = str(raw)
        rows.append((day, text))
    if not rows:
        raise NoMarketDataError(
            symbol, symbol, f"no {indicator} values between {start} and {as_of_date}"
        )
    rows.sort(key=lambda row: row[0])
    header = f"## {indicator} values from {start} to {as_of_date}:\n\n"
    return header + "\n".join(f"{day}: {value}" for day, value in rows) + "\n"
