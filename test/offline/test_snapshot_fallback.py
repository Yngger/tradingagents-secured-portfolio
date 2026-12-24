"""Snapshot fallback tests (Yahoo unavailable -> configured market vendor chain)."""

from __future__ import annotations

import pandas as pd
import pytest

from tradingagents.agents import tools
from tradingagents.dataflows import snapshot_fallback
from tradingagents.dataflows.errors import NoMarketDataError, VendorUnavailableError


def _csv_bars(n=320, end="2026-12-24"):
    dates = pd.bdate_range(end=end, periods=n)
    prices = [100.0 + i * 0.25 for i in range(n)]
    frame = pd.DataFrame({
        "timestamp": dates.strftime("%Y-%m-%d"),
        "open": prices,
        "high": [p + 1 for p in prices],
        "low": [p - 1 for p in prices],
        "close": [p + 0.5 for p in prices],
        "volume": [1_000_000 + i * 100 for i in range(n)],
    })
    return frame.to_csv(index=False)


def test_vendor_snapshot_uses_configured_bars_and_computes_indicators(monkeypatch):
    captured = {}

    def fake_fetch(symbol, start, end):
        captured.update({"symbol": symbol, "start": start, "end": end})
        return _csv_bars()

    monkeypatch.setattr(snapshot_fallback, "fetch_stock_data", fake_fetch)
    out = snapshot_fallback.build_vendor_market_snapshot("SPCX", "2026-12-24", look_back_days=5)
    assert "Verified market data snapshot for SPCX (vendor fallback)" in out
    assert "configured market-data vendor chain" in out
    assert "Latest trading row used: 2026-12-24" in out
    assert "close_200_sma" in out
    assert "rsi" in out
    assert "### Recent verified closes (last 5 rows)" in out
    assert captured["symbol"] == "SPCX"
    assert captured["end"] == "2026-12-24"
    # warm-up window reaches back at least 420 days for 200-day indicators
    assert captured["start"] <= "2025-10-31"


@pytest.mark.parametrize(
    "raw, exc_type",
    [
        ("DATA_UNAVAILABLE: no vendor", VendorUnavailableError),
        ("NO_DATA_AVAILABLE: unknown symbol", NoMarketDataError),
        ("", VendorUnavailableError),
        ("timestamp,open\n2026-01-01,1\n", VendorUnavailableError),
        ("timestamp,open,high,low,close,volume\n2026-12-25,1,1,1,1,1\n", NoMarketDataError),
    ],
)
def test_vendor_snapshot_error_paths(monkeypatch, raw, exc_type):
    monkeypatch.setattr(snapshot_fallback, "fetch_stock_data", lambda s, a, b: raw)
    with pytest.raises(exc_type):
        snapshot_fallback.build_vendor_market_snapshot("SPCX", "2026-12-24")


def test_tool_falls_back_when_yahoo_snapshot_unavailable(monkeypatch):
    def yahoo_down(*args, **kwargs):
        raise VendorUnavailableError("Yahoo Finance request failed: ConnectionError")

    monkeypatch.setattr(tools, "build_verified_market_snapshot", yahoo_down)
    monkeypatch.setattr(tools, "build_vendor_market_snapshot", lambda *a, **k: "FALLBACK SNAPSHOT")
    out = tools.get_verified_market_snapshot.func("SPCX", "2026-12-24", trade_date="2026-12-24")
    assert out == "FALLBACK SNAPSHOT"


def test_tool_returns_data_unavailable_when_both_snapshots_fail(monkeypatch):
    def yahoo_down(*args, **kwargs):
        raise VendorUnavailableError("Yahoo down")

    def fallback_down(*args, **kwargs):
        raise VendorUnavailableError("all configured vendors failed")

    monkeypatch.setattr(tools, "build_verified_market_snapshot", yahoo_down)
    monkeypatch.setattr(tools, "build_vendor_market_snapshot", fallback_down)
    out = tools.get_verified_market_snapshot.func("SPCX", "2026-12-24", trade_date="2026-12-24")
    assert out.startswith("DATA_UNAVAILABLE")


def test_tool_keeps_no_data_when_yahoo_answered_no_rows(monkeypatch):
    called = []

    def no_rows(*args, **kwargs):
        raise NoMarketDataError("ZZZZ", "ZZZZ", "no price rows")

    monkeypatch.setattr(tools, "build_verified_market_snapshot", no_rows)
    monkeypatch.setattr(tools, "build_vendor_market_snapshot", lambda *a, **k: called.append(1))
    out = tools.get_verified_market_snapshot.func("ZZZZ", "2026-12-24", trade_date="2026-12-24")
    assert out.startswith("NO_DATA_AVAILABLE")
    assert called == []
