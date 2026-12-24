"""Twelve Data vendor: daily OHLCV and technical indicators.

Requires ``TWELVE_DATA_API_KEY`` (alias ``TWELVEDATA_API_KEY``). Free plans
offer a daily request quota and burst limits; rate-limit responses are retried
with exponential backoff and then raise ``VendorUnavailableError`` so the
router can fall back to another configured vendor (for example Eastmoney or
Alpha Vantage).

Indicators are requested with a fixed warm-up window long enough for 200-day
moving averages; only the requested ``look_back_days`` window is rendered.
Successful responses are cached briefly so repeated or overlapping calls
(macd/macds/macdh, or the same indicator in a snapshot fallback) do not spend
extra quota. VWMA is computed locally from daily close/volume.
"""

from __future__ import annotations

import copy
import os
import threading
import time
from datetime import datetime, timedelta

from tradingagents.dataflows.errors import (
    NoMarketDataError,
    VendorNotConfiguredError,
    VendorUnavailableError,
)
from tradingagents.dataflows.net import get_scrubbed

API_BASE = "https://api.twelvedata.com"
REQUEST_TIMEOUT = 30
CACHE_TTL_SECONDS = 300
WARMUP_CALENDAR_DAYS = 400
MAX_RETRIES = int(os.getenv("TWELVE_DATA_MAX_RETRIES", "2"))
RETRY_BASE_SECONDS = float(os.getenv("TWELVE_DATA_RETRY_BASE_SECONDS", "2.0"))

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

_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
_SLEEP = time.sleep


class TwelveDataRateLimitError(VendorUnavailableError):
    """Twelve Data quota/burst limit reached."""


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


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
        raise TwelveDataRateLimitError(f"Twelve Data rate limit: {message}")
    if code in (400, 404) or "symbol" in low or "not found" in low:
        raise NoMarketDataError(symbol, symbol, message)
    raise VendorUnavailableError(f"Twelve Data error: {message}")


def _request(path: str, params: dict, symbol: str, *, use_cache: bool = True) -> dict:
    key = get_api_key()
    cache_key = (path, tuple(sorted((str(k), str(v)) for k, v in params.items())))
    now = time.monotonic()
    if use_cache:
        with _CACHE_LOCK:
            cached = _CACHE.get(cache_key)
            if cached and now - cached[0] < CACHE_TTL_SECONDS:
                return copy.deepcopy(cached[1])

    query = {**params, "apikey": key, "format": "JSON"}
    attempt = 0
    while True:
        try:
            response = get_scrubbed(
                f"{API_BASE}/{path}", params=query, timeout=REQUEST_TIMEOUT, secret=key
            )
            try:
                payload = response.json()
            except ValueError:
                raise VendorUnavailableError("Twelve Data returned a non-JSON response") from None
        except Exception as exc:
            body = getattr(exc, "response", None)
            status = getattr(body, "status_code", None)
            payload = None
            if body is not None and status in (400, 404, 429):
                try:
                    payload = body.json()
                except Exception:
                    payload = None
            if not isinstance(payload, dict):
                raise VendorUnavailableError(f"Twelve Data request failed: {exc}") from None
        if not isinstance(payload, dict):
            raise VendorUnavailableError("Twelve Data returned an unexpected response shape")
        try:
            _extract_error(payload, symbol, key)
        except TwelveDataRateLimitError:
            if attempt >= MAX_RETRIES:
                raise
            attempt += 1
            _SLEEP(RETRY_BASE_SECONDS * (2 ** (attempt - 1)))
            continue
        if use_cache:
            with _CACHE_LOCK:
                _CACHE[cache_key] = (time.monotonic(), copy.deepcopy(payload))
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


def _time_series_rows(
    symbol: str, start_date: str, end_date: str
) -> list[tuple[str, float, float, float, float, float]]:
    params = {
        "symbol": symbol,
        "interval": "1day",
        "start_date": start_date,
        "end_date": end_date,
        "order": "ASC",
        "outputsize": 5000,
    }
    payload = _request("time_series", params, symbol)
    rows: list[tuple[str, float, float, float, float, float]] = []
    for item in payload.get("values") or []:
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
    rows.sort(key=lambda row: row[0])
    return rows


def get_stock(symbol: str, start_date: str, end_date: str) -> str:
    """Daily OHLCV for ``symbol`` between inclusive dates, as CSV text."""
    start = _validate_date(start_date, "start_date")
    end = _validate_date(end_date, "end_date")
    if end < start:
        raise ValueError(f"end_date {end_date} is before start_date {start_date}")
    rows = _time_series_rows(symbol, start_date, end_date)
    if not rows:
        raise NoMarketDataError(
            symbol, symbol, f"no daily rows between {start_date} and {end_date}"
        )
    lines = ["timestamp,open,high,low,close,volume"]
    lines.extend(
        f"{day},{open_:.4f},{high:.4f},{low:.4f},{close:.4f},{volume:.0f}"
        for day, open_, high, low, close, volume in rows
    )
    return "\n".join(lines) + "\n"


def _get_vwma(symbol: str, as_of_date: str, look_back_days: int, time_period: int) -> str:
    as_of = _validate_date(as_of_date, "as_of_date")
    start = (as_of - timedelta(days=WARMUP_CALENDAR_DAYS)).strftime("%Y-%m-%d")
    rows = _time_series_rows(symbol, start, as_of_date)
    window_start = as_of - timedelta(days=max(1, look_back_days))
    period = max(2, int(time_period))
    lines: list[str] = []
    for index in range(period - 1, len(rows)):
        window = rows[index - period + 1 : index + 1]
        volume_sum = sum(row[5] for row in window)
        if volume_sum <= 0:
            continue
        vwma = sum(row[4] * row[5] for row in window) / volume_sum
        day = rows[index][0]
        if datetime.strptime(day, "%Y-%m-%d") < window_start:
            continue
        lines.append(f"{day}: {vwma:.4f}")
    if not lines:
        raise NoMarketDataError(
            symbol, symbol, f"no vwma values between {start} and {as_of_date}"
        )
    header = f"## vwma values from {window_start:%Y-%m-%d} to {as_of_date}:\n\n"
    return header + "\n".join(lines) + "\n"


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
    as_of = _validate_date(as_of_date, "as_of_date")
    if indicator == "vwma":
        return _get_vwma(symbol, as_of_date, look_back_days, time_period)
    if indicator not in _INDICATORS:
        raise NoMarketDataError(
            symbol,
            symbol,
            f"Twelve Data adapter does not implement indicator {indicator!r}",
        )
    endpoint, base_params, field = _INDICATORS[indicator]
    # Fixed warm-up window: long enough for 200-period indicators and identical
    # for macd/macds/macdh so the cached response is shared across calls.
    request_start = (as_of - timedelta(days=WARMUP_CALENDAR_DAYS)).strftime("%Y-%m-%d")
    params: dict[str, object] = {
        "symbol": symbol,
        "interval": "1day",
        "start_date": request_start,
        "end_date": as_of_date,
        "outputsize": 5000,
    }
    if endpoint != "macd":
        params.update(base_params)
    if "series_type" in base_params or endpoint == "macd":
        params["series_type"] = "close"
    payload = _request(endpoint, params, symbol)
    values = payload.get("values") or []

    window_start = as_of - timedelta(days=max(1, look_back_days))
    rows: list[tuple[str, str]] = []
    for item in values:
        day = str(item.get("datetime", ""))[:10]
        raw = item.get(field)
        if not day or raw is None:
            continue
        try:
            day_dt = datetime.strptime(day, "%Y-%m-%d")
        except ValueError:
            continue
        if day_dt < window_start or day > as_of_date:
            continue
        try:
            number = float(str(raw).replace(",", ""))
            text = "N/A" if number != number else f"{number:.4f}"
        except (TypeError, ValueError):
            text = str(raw)
        rows.append((day, text))
    if not rows:
        raise NoMarketDataError(
            symbol, symbol, f"no {indicator} values between {window_start:%Y-%m-%d} and {as_of_date}"
        )
    rows.sort(key=lambda row: row[0])
    header = f"## {indicator} values from {window_start:%Y-%m-%d} to {as_of_date}:\n\n"
    return header + "\n".join(f"{day}: {value}" for day, value in rows) + "\n"
