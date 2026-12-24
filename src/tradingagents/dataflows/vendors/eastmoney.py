"""Eastmoney keyless adapter for US stock/ETF daily bars and indicators.

Eastmoney's public quote endpoints need no API key. Symbol resolution uses the
public suggestion endpoint to map a ticker to its ``<market>.<code>`` secid
(e.g. ``105.NVDA`` NASDAQ, ``106.KO`` NYSE, ``107.SPY`` AMEX ETF), then the
daily K-line endpoint supplies OHLCV. Technical indicators are computed locally
from those bars with ``stockstats``, so no extra vendor calls are made.

US stocks and ETFs are supported. Network/API failures raise
``VendorUnavailableError``; unknown symbols or empty windows raise
``NoMarketDataError``.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta

import pandas as pd
import requests

from tradingagents.dataflows.errors import NoMarketDataError, VendorUnavailableError

SEARCH_URL = "https://searchapi.eastmoney.com/api/suggest/get"
KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
PUBLIC_SEARCH_TOKEN = "D43BF722C8E33BDC906FB84D85E326E8"
REQUEST_TIMEOUT = 20
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
}
_SUPPORTED_INDICATORS = frozenset({
    "close_50_sma", "close_200_sma", "close_10_ema", "macd", "macds", "macdh",
    "rsi", "boll", "boll_ub", "boll_lb", "atr", "vwma",
})

_SECID_CACHE: dict[str, str] = {}
_CACHE_LOCK = threading.Lock()


def _http_json(url: str, params: dict) -> dict:
    try:
        response = requests.get(url, params=params, headers=_HEADERS, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        raise VendorUnavailableError(f"Eastmoney request failed: {exc}") from None
    if not isinstance(payload, dict):
        raise VendorUnavailableError("Eastmoney returned an unexpected response shape")
    return payload


def _resolve_secid(symbol: str) -> str:
    canonical = symbol.strip().upper()
    if not canonical:
        raise NoMarketDataError(symbol, symbol, "empty ticker")
    with _CACHE_LOCK:
        cached = _SECID_CACHE.get(canonical)
    if cached:
        return cached
    payload = _http_json(
        SEARCH_URL,
        {"input": canonical, "type": "14", "token": PUBLIC_SEARCH_TOKEN, "count": "10"},
    )
    rows = ((payload.get("QuotationCodeTable") or {}).get("Data")) or []
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get("Code") or "").upper()
        quote_id = str(row.get("QuoteID") or "")
        if code == canonical and "." in quote_id:
            with _CACHE_LOCK:
                _SECID_CACHE[canonical] = quote_id
            return quote_id
    raise NoMarketDataError(symbol, canonical, "symbol not found in Eastmoney US quotes")


def _fetch_bars(symbol: str, start_date: str, end_date: str) -> pd.DataFrame:
    try:
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ValueError(f"dates must be YYYY-MM-DD, got {start_date!r}..{end_date!r}") from None
    if end < start:
        raise ValueError(f"end_date {end_date} is before start_date {start_date}")
    secid = _resolve_secid(symbol)
    payload = _http_json(
        KLINE_URL,
        {
            "secid": secid,
            "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56",
            "klt": "101",
            "fqt": "1",
            "beg": start.strftime("%Y%m%d"),
            "end": end.strftime("%Y%m%d"),
            "lmt": "1000000",
        },
    )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise NoMarketDataError(symbol, symbol, "no Eastmoney data for symbol")
    rows = []
    for line in data.get("klines") or []:
        parts = str(line).split(",")
        if len(parts) < 6:
            continue
        try:
            day, open_, close, high, low, volume = parts[:6]
            values = [float(open_), float(close), float(high), float(low), float(volume)]
        except (TypeError, ValueError):
            continue
        if day < start_date or day > end_date:
            continue
        if any(value != value or value < 0 for value in values) or values[0] <= 0 or values[1] <= 0:
            continue
        rows.append((day, values[0], values[2], values[3], values[1], values[4]))
    if not rows:
        raise NoMarketDataError(
            symbol, symbol, f"no daily rows between {start_date} and {end_date}"
        )
    rows.sort(key=lambda row: row[0])
    frame = pd.DataFrame(rows, columns=["Date", "Open", "High", "Low", "Close", "Volume"])
    frame["Date"] = pd.to_datetime(frame["Date"])
    return frame


def get_stock(symbol: str, start_date: str, end_date: str) -> str:
    """Daily OHLCV for ``symbol`` between inclusive dates, as CSV text."""
    frame = _fetch_bars(symbol, start_date, end_date)
    lines = ["timestamp,open,high,low,close,volume"]
    for row in frame.itertuples(index=False):
        day = row.Date.strftime("%Y-%m-%d")
        lines.append(
            f"{day},{row.Open:.4f},{row.High:.4f},{row.Low:.4f},{row.Close:.4f},{row.Volume:.0f}"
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
    """Compute a technical-indicator window ending on ``as_of_date`` locally."""
    if indicator not in _SUPPORTED_INDICATORS:
        raise NoMarketDataError(
            symbol, symbol, f"Eastmoney adapter does not compute indicator {indicator!r}"
        )
    as_of = datetime.strptime(as_of_date, "%Y-%m-%d")
    history_start = as_of - timedelta(days=max(320, int(look_back_days) + 420))
    frame = _fetch_bars(symbol, history_start.strftime("%Y-%m-%d"), as_of_date)
    try:
        from stockstats import wrap

        stats = wrap(frame.copy())
        series = stats[indicator]
    except Exception as exc:
        raise NoMarketDataError(
            symbol, symbol, f"{indicator} could not be computed: {exc}"
        ) from None

    window_start = as_of - timedelta(days=max(1, int(look_back_days)))
    lines = []
    for day, value in zip(frame["Date"], series, strict=True):
        if day < window_start:
            continue
        text = "N/A" if pd.isna(value) else f"{float(value):.4f}"
        lines.append(f"{day.strftime('%Y-%m-%d')}: {text}")
    if not lines:
        raise NoMarketDataError(
            symbol, symbol, f"no {indicator} values between {window_start:%Y-%m-%d} and {as_of_date}"
        )
    header = f"## {indicator} values from {window_start:%Y-%m-%d} to {as_of_date}:\n\n"
    return header + "\n".join(lines) + "\n"
