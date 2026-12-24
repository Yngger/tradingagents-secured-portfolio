"""Market snapshot fallback built from the configured market-data vendors.

The upstream verification snapshot reads Yahoo directly. When Yahoo is
unavailable (rate limited or blocked), the market analyst should still get a
deterministic latest-OHLCV + indicators + recent-closes block from the
configured core vendor chain (e.g. Twelve Data -> Eastmoney -> Alpha Vantage).
This module reuses the same stockstats indicator set and output shape as the
Yahoo snapshot, and states clearly that it came from the fallback path.
"""

from __future__ import annotations

from io import StringIO

import pandas as pd
from stockstats import wrap

from tradingagents.dataflows.errors import NoMarketDataError, VendorUnavailableError
from tradingagents.dataflows.vendors.yahoo.common import price_text

DEFAULT_SNAPSHOT_INDICATORS: tuple[str, ...] = (
    "close_10_ema", "close_50_sma", "close_200_sma",
    "rsi", "boll", "boll_ub", "boll_lb",
    "macd", "macds", "macdh", "atr",
)


def _fmt(value) -> str:
    if value is None or (not isinstance(value, (list, dict)) and pd.isna(value)):
        return "N/A"
    if isinstance(value, pd.Timestamp):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return price_text(value)
    return str(value)


def fetch_stock_data(symbol: str, start_date: str, end_date: str) -> str:
    """Call the configured core vendor chain (monkeypatched in tests)."""
    from tradingagents.dataflows.router import route_to_vendor

    return route_to_vendor("get_stock_data", symbol, start_date, end_date)


def _parse_frame(text: str, symbol: str, as_of_date: str) -> pd.DataFrame:
    if not isinstance(text, str) or not text.strip():
        raise VendorUnavailableError("snapshot fallback returned no market data")
    stripped = text.strip()
    if stripped.startswith(("DATA_UNAVAILABLE", "NO_DATA_AVAILABLE")):
        if stripped.startswith("NO_DATA_AVAILABLE"):
            raise NoMarketDataError(symbol, symbol, stripped[:200])
        raise VendorUnavailableError(stripped[:240])
    lines = [line for line in stripped.splitlines() if not line.lstrip().startswith("#")]
    csv_text = "\n".join(lines).strip()
    if not csv_text:
        raise VendorUnavailableError("snapshot fallback returned no CSV rows")
    try:
        frame = pd.read_csv(StringIO(csv_text))
    except Exception as exc:
        raise VendorUnavailableError(f"snapshot fallback CSV is unreadable: {exc}") from None
    rename = {str(col).lower(): str(col) for col in frame.columns}
    required = ["timestamp", "open", "high", "low", "close", "volume"]
    if "timestamp" not in rename and "date" in rename:
        rename["timestamp"] = rename["date"]
    missing = [name for name in required if name not in rename and not (name == "timestamp" and "date" in rename)]
    if missing:
        raise VendorUnavailableError(f"snapshot fallback CSV missing columns: {missing}")
    out = pd.DataFrame()
    date_col = rename.get("timestamp") or rename.get("date")
    out["Date"] = pd.to_datetime(frame[date_col], errors="coerce")
    for name in ("open", "high", "low", "close", "volume"):
        out[name.capitalize()] = pd.to_numeric(frame[rename[name]], errors="coerce")
    out = out.dropna(subset=["Date", "Close"])
    out = out[out["Date"] <= pd.to_datetime(as_of_date)].sort_values("Date")
    if out.empty:
        raise NoMarketDataError(
            symbol, symbol, f"no fallback price rows on or before {as_of_date}"
        )
    return out


def build_vendor_market_snapshot(
    symbol: str,
    as_of_date: str,
    look_back_days: int = 30,
    indicators: tuple[str, ...] | None = None,
) -> str:
    """Build the verification snapshot from the configured market vendor chain."""
    as_of = pd.to_datetime(as_of_date)
    start_date = (as_of - pd.Timedelta(days=max(420, int(look_back_days) + 420))).strftime("%Y-%m-%d")
    raw = fetch_stock_data(symbol, start_date, as_of_date)
    df = _parse_frame(raw, symbol, as_of_date)
    stock_df = wrap(df.copy())

    selected = tuple(indicators or DEFAULT_SNAPSHOT_INDICATORS)
    indicator_values: dict[str, str] = {}
    for name in selected:
        try:
            stock_df[name]
            indicator_values[name] = _fmt(stock_df.iloc[-1][name])
        except Exception as exc:  # noqa: BLE001 - one bad indicator must not sink the snapshot
            indicator_values[name] = f"N/A ({type(exc).__name__})"

    latest = df.iloc[-1]
    latest_date = _fmt(latest["Date"])
    window = max(1, min(int(look_back_days), 30))
    recent = df.tail(window)

    lines = [
        f"## Verified market data snapshot for {symbol.upper()} (vendor fallback)",
        "",
        f"- Requested analysis date: {as_of_date}",
        f"- Latest trading row used: {latest_date}",
        "- Yahoo Finance verification was unavailable; this snapshot was built from the configured market-data vendor chain.",
        "- Rows after the requested analysis date are excluded before verification.",
        "",
        "### Latest verified OHLCV row",
        "",
        "| Field | Value |",
        "|---|---:|",
    ]
    for field in ("Open", "High", "Low", "Close", "Volume"):
        lines.append(f"| {field} | {_fmt(latest.get(field))} |")
    lines += ["", "### Verified technical indicators (latest row)", "",
              "| Indicator | Value |", "|---|---:|"]
    for name, value in indicator_values.items():
        lines.append(f"| {name} | {value} |")
    lines += ["", f"### Recent verified closes (last {len(recent)} rows)", "",
              "| Date | Close |", "|---|---:|"]
    for _, row in recent.iterrows():
        lines.append(f"| {_fmt(row['Date'])} | {_fmt(row.get('Close'))} |")
    lines += [
        "",
        "Use this snapshot as the source of truth for exact OHLCV, price-level, "
        "and indicator-value claims. If another tool output conflicts with it, "
        "flag the discrepancy rather than inventing a reconciled number. Do not "
        "claim historical validation, support/resistance bounces, or exact "
        "percentage moves unless directly supported by tool output with concrete "
        "dates and prices.",
    ]
    return "\n".join(lines)

