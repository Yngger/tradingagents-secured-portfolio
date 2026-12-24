"""Tests for the Twelve Data and Eastmoney market-data adapters."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from tradingagents.dataflows import router
from tradingagents.dataflows.errors import (
    NoMarketDataError,
    VendorNotConfiguredError,
    VendorUnavailableError,
)
from tradingagents.dataflows.vendors import eastmoney, twelvedata


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def _payload(values, status="ok"):
    return {"meta": {"symbol": "AAPL"}, "values": values, "status": status}


# --- Twelve Data -----------------------------------------------------------


def test_twelve_data_get_stock_filters_sorts_and_formats_csv(monkeypatch):
    monkeypatch.setenv("TWELVE_DATA_API_KEY", "td-secret-key-123")
    captured = {}

    def fake_get(url, params, timeout, secret):
        captured.update({"url": url, "params": params, "secret": secret})
        return _FakeResponse(
            _payload(
                [
                    {"datetime": "2026-12-18", "open": "10", "high": "12", "low": "9", "close": "11", "volume": "100"},
                    {"datetime": "2026-12-15", "open": "8", "high": "9", "low": "7", "close": "8.5", "volume": "50"},
                    {"datetime": "2026-12-20", "open": "99", "high": "99", "low": "99", "close": "99", "volume": "1"},
                ]
            )
        )

    monkeypatch.setattr(twelvedata, "get_scrubbed", fake_get)
    out = twelvedata.get_stock("AAPL", "2026-12-15", "2026-12-18")
    lines = out.strip().splitlines()
    assert lines[0] == "timestamp,open,high,low,close,volume"
    assert lines[1].startswith("2026-12-15,8.0000")
    assert lines[2].startswith("2026-12-18,10.0000")
    assert "2026-12-20" not in out
    assert captured["url"].endswith("/time_series")
    assert captured["params"]["symbol"] == "AAPL"
    assert captured["params"]["interval"] == "1day"
    assert captured["params"]["apikey"] == "td-secret-key-123"
    assert captured["secret"] == "td-secret-key-123"


def test_twelve_data_requires_key(monkeypatch):
    monkeypatch.delenv("TWELVE_DATA_API_KEY", raising=False)
    monkeypatch.delenv("TWELVEDATA_API_KEY", raising=False)
    with pytest.raises(VendorNotConfiguredError):
        twelvedata.get_stock("AAPL", "2026-12-15", "2026-12-18")


def test_twelve_data_accepts_alias_key_env(monkeypatch):
    monkeypatch.delenv("TWELVE_DATA_API_KEY", raising=False)
    monkeypatch.setenv("TWELVEDATA_API_KEY", "alias-key-123")
    monkeypatch.setattr(
        twelvedata, "get_scrubbed",
        lambda *a, **k: _FakeResponse(_payload([
            {"datetime": "2026-12-18", "open": "10", "high": "12", "low": "9", "close": "11", "volume": "100"}
        ])),
    )
    assert "2026-12-18" in twelvedata.get_stock("AAPL", "2026-12-15", "2026-12-18")


def test_twelve_data_rate_limit_and_symbol_errors(monkeypatch):
    monkeypatch.setenv("TWELVE_DATA_API_KEY", "td-secret-key-123")

    def rate_limited(*a, **k):
        return _FakeResponse({"status": "error", "code": 429, "message": "API limit reached for key td-secret-key-123"})

    monkeypatch.setattr(twelvedata, "get_scrubbed", rate_limited)
    with pytest.raises(VendorUnavailableError) as caught:
        twelvedata.get_stock("AAPL", "2026-12-15", "2026-12-18")
    assert "td-secret-key-123" not in str(caught.value)

    def bad_symbol(*a, **k):
        return _FakeResponse({"status": "error", "code": 400, "message": "symbol not found"})

    monkeypatch.setattr(twelvedata, "get_scrubbed", bad_symbol)
    with pytest.raises(NoMarketDataError):
        twelvedata.get_stock("NOPE", "2026-12-15", "2026-12-18")


def test_twelve_data_request_failure_and_non_json(monkeypatch):
    monkeypatch.setenv("TWELVE_DATA_API_KEY", "td-secret-key-123")

    def boom(*a, **k):
        raise OSError("network down")

    monkeypatch.setattr(twelvedata, "get_scrubbed", boom)
    with pytest.raises(VendorUnavailableError):
        twelvedata.get_stock("AAPL", "2026-12-15", "2026-12-18")

    monkeypatch.setattr(twelvedata, "get_scrubbed", lambda *a, **k: _FakeResponse(ValueError("not json")))
    with pytest.raises(VendorUnavailableError):
        twelvedata.get_stock("AAPL", "2026-12-15", "2026-12-18")


def test_twelve_data_empty_and_invalid_dates(monkeypatch):
    monkeypatch.setenv("TWELVE_DATA_API_KEY", "td-secret-key-123")
    monkeypatch.setattr(twelvedata, "get_scrubbed", lambda *a, **k: _FakeResponse(_payload([])))
    with pytest.raises(NoMarketDataError):
        twelvedata.get_stock("AAPL", "2026-12-15", "2026-12-18")
    with pytest.raises(ValueError):
        twelvedata.get_stock("AAPL", "2026/12/15", "2026-12-18")
    with pytest.raises(ValueError):
        twelvedata.get_stock("AAPL", "2026-12-18", "2026-12-15")


def test_twelve_data_indicator_maps_endpoints_and_fields(monkeypatch):
    monkeypatch.setenv("TWELVE_DATA_API_KEY", "td-secret-key-123")
    captured = {}

    def fake_get(url, params, timeout, secret):
        captured.update({"path": url.rsplit("/", 1)[-1], "params": params})
        return _FakeResponse(
            _payload([
                {"datetime": "2026-12-18", "rsi": "45.5"},
                {"datetime": "2026-12-17", "rsi": "40.25"},
                {"datetime": "2026-12-01", "rsi": "10.0"},
            ])
        )

    monkeypatch.setattr(twelvedata, "get_scrubbed", fake_get)
    out = twelvedata.get_indicator("AAPL", "rsi", "2026-12-19", 5)
    assert captured["path"] == "rsi"
    assert captured["params"]["start_date"] == "2026-12-14"
    assert captured["params"]["end_date"] == "2026-12-19"
    assert "2026-12-17: 40.2500" in out
    assert "2026-12-18: 45.5000" in out
    assert "2026-12-01" not in out

    def macd_get(url, params, timeout, secret):
        return _FakeResponse(_payload([
            {"datetime": "2026-12-18", "macd": "-1.2", "macd_signal": "-1.0", "macd_hist": "-0.2"}
        ]))

    monkeypatch.setattr(twelvedata, "get_scrubbed", macd_get)
    assert "-1.2000" in twelvedata.get_indicator("AAPL", "macd", "2026-12-19", 5)
    assert "-1.0000" in twelvedata.get_indicator("AAPL", "macds", "2026-12-19", 5)
    assert "-0.2000" in twelvedata.get_indicator("AAPL", "macdh", "2026-12-19", 5)


def test_twelve_data_indicator_unsupported_and_empty(monkeypatch):
    monkeypatch.setenv("TWELVE_DATA_API_KEY", "td-secret-key-123")
    with pytest.raises(NoMarketDataError):
        twelvedata.get_indicator("AAPL", "vwma", "2026-12-19", 5)
    monkeypatch.setattr(twelvedata, "get_scrubbed", lambda *a, **k: _FakeResponse(_payload([])))
    with pytest.raises(NoMarketDataError):
        twelvedata.get_indicator("AAPL", "rsi", "2026-12-19", 5)


# --- Eastmoney -------------------------------------------------------------


def _bars_df(n=340):
    dates = pd.bdate_range(end="2026-12-19", periods=n)
    prices = [100.0 + i * 0.2 for i in range(n)]
    return pd.DataFrame(
        {
            "Date": dates,
            "Open": prices,
            "High": [p + 1 for p in prices],
            "Low": [p - 1 for p in prices],
            "Close": [p + 0.5 for p in prices],
            "Volume": [1_000_000] * n,
        }
    )


def test_eastmoney_get_stock_resolves_secid_and_formats_csv(monkeypatch):
    calls = []

    def fake_http(url, params):
        calls.append((url, params))
        if url == eastmoney.SEARCH_URL:
            return {
                "QuotationCodeTable": {
                    "Data": [
                        {"Code": "SPY", "QuoteID": "107.SPY", "Classify": "UsStock"},
                        {"Code": "SPYOTHER", "QuoteID": "105.SPYOTHER"},
                    ]
                }
            }
        assert params["secid"] == "107.SPY"
        return {
            "data": {
                "code": "SPY",
                "klines": [
                    "2026-11-10,173.720,168.640,174.440,165.640,429273200",
                    "2026-11-09,170.000,171.000,172.000,169.000,1000",
                ],
            }
        }

    monkeypatch.setattr(eastmoney, "_http_json", fake_http)
    eastmoney._SECID_CACHE.clear()
    out = eastmoney.get_stock("SPY", "2026-11-10", "2026-11-19")
    lines = out.strip().splitlines()
    assert lines[0] == "timestamp,open,high,low,close,volume"
    assert lines[1].startswith("2026-11-10,173.7200,174.4400,165.6400,168.6400")
    assert "2026-11-09" not in out
    assert calls[0][1]["input"] == "SPY"
    # second call uses cached secid
    eastmoney._SECID_CACHE.clear()
    out2 = eastmoney.get_stock("spy", "2026-11-10", "2026-11-19")
    assert out2 == out


def test_eastmoney_unknown_symbol_and_empty_data(monkeypatch):
    monkeypatch.setattr(
        eastmoney, "_http_json",
        lambda url, params: {"QuotationCodeTable": {"Data": [{"Code": "OTHER", "QuoteID": "105.OTHER"}]}},
    )
    eastmoney._SECID_CACHE.clear()
    with pytest.raises(NoMarketDataError):
        eastmoney.get_stock("NOPE", "2026-11-10", "2026-11-19")

    monkeypatch.setattr(eastmoney, "_resolve_secid", lambda symbol: "107.SPY")
    monkeypatch.setattr(eastmoney, "_http_json", lambda url, params: {"data": None})
    with pytest.raises(NoMarketDataError):
        eastmoney.get_stock("SPY", "2026-11-10", "2026-11-19")

    monkeypatch.setattr(eastmoney, "_http_json", lambda url, params: {"data": {"klines": []}})
    with pytest.raises(NoMarketDataError):
        eastmoney.get_stock("SPY", "2026-11-10", "2026-11-19")


def test_eastmoney_network_errors_become_vendor_unavailable(monkeypatch):
    def boom(*a, **k):
        raise ConnectionError("reset")

    monkeypatch.setattr(eastmoney.requests, "get", boom)
    eastmoney._SECID_CACHE.clear()
    with pytest.raises(VendorUnavailableError):
        eastmoney._http_json(eastmoney.KLINE_URL, {})

    class BadJsonResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            raise ValueError("not json")

    monkeypatch.setattr(eastmoney.requests, "get", lambda *a, **k: BadJsonResponse())
    with pytest.raises(VendorUnavailableError):
        eastmoney._http_json(eastmoney.KLINE_URL, {})


def test_eastmoney_indicator_computes_locally(monkeypatch):
    monkeypatch.setattr(eastmoney, "_fetch_bars", lambda symbol, start, end: _bars_df())
    out = eastmoney.get_indicator("SPY", "rsi", "2026-12-19", 5)
    assert out.startswith("## rsi values from 2026-12-14 to 2026-12-19:")
    assert "2026-12-19:" in out
    out2 = eastmoney.get_indicator("SPY", "close_50_sma", "2026-12-19", 3)
    assert "2026-12-19:" in out2
    with pytest.raises(NoMarketDataError):
        eastmoney.get_indicator("SPY", "unknown_indicator", "2026-12-19", 5)


def test_new_vendors_are_registered_in_router():
    assert router.VENDOR_METHODS["get_stock_data"]["twelve_data"] is twelvedata.get_stock
    assert router.VENDOR_METHODS["get_stock_data"]["eastmoney"] is eastmoney.get_stock
    assert router.VENDOR_METHODS["get_indicators"]["twelve_data"] is twelvedata.get_indicator
    assert router.VENDOR_METHODS["get_indicators"]["eastmoney"] is eastmoney.get_indicator
