"""Derived fundamentals tests: SEC annual facts + latest market price."""

from __future__ import annotations

import pytest

from tradingagents.dataflows import router
from tradingagents.dataflows.errors import NoMarketDataError
from tradingagents.dataflows.vendors import derived_fundamentals, sec_edgar


def _facts():
    filed = "2026-02-15"

    def duration(tag, value):
        return {
            tag: {
                "units": {
                    "USD": [
                        {
                            "start": "2025-01-01",
                            "end": "2025-12-31",
                            "val": value,
                            "filed": filed,
                            "form": "10-K",
                        }
                    ]
                }
            }
        }

    def instant(tag, value, unit="USD"):
        return {
            tag: {
                "units": {
                    unit: [
                        {
                            "end": "2025-12-31",
                            "val": value,
                            "filed": filed,
                            "form": "10-K",
                        }
                    ]
                }
            }
        }

    us_gaap = {}
    us_gaap.update(duration("RevenueFromContractWithCustomerExcludingAssessedTax", 100e9))
    us_gaap.update(duration("NetIncomeLoss", 10e9))
    us_gaap.update(duration("OperatingIncomeLoss", 20e9))
    us_gaap.update({
        "EarningsPerShareDiluted": {
            "units": {"USD/shares": [{
                "start": "2025-01-01", "end": "2025-12-31", "val": 2.0,
                "filed": filed, "form": "10-K",
            }]}
        }
    })
    us_gaap.update(duration("NetCashProvidedByUsedInOperatingActivities", 15e9))
    us_gaap.update(duration("PaymentsToAcquirePropertyPlantAndEquipment", 5e9))
    us_gaap.update(instant("Assets", 100e9))
    us_gaap.update(instant("Liabilities", 40e9))
    us_gaap.update(instant("CashAndCashEquivalentsAtCarryingValue", 20e9))
    us_gaap.update(instant("StockholdersEquity", 60e9))
    us_gaap.update(instant("CommonStockSharesOutstanding", 5e9, unit="shares"))
    return {"facts": {"us-gaap": us_gaap, "dei": {}}}


@pytest.fixture
def sec_fixture(monkeypatch):
    monkeypatch.setattr(sec_edgar, "cik_for", lambda ticker: "0001234567")
    monkeypatch.setattr(sec_edgar, "_cached_json", lambda url, name: _facts())


def test_derived_fundamentals_computes_valuation_ratios(monkeypatch, sec_fixture):
    monkeypatch.setattr(derived_fundamentals, "_latest_price", lambda ticker, day: (50.0, "2026-12-23"))
    out = derived_fundamentals.get_fundamentals("SPCX", "2026-12-24")
    assert "Derived fundamentals for SPCX" in out
    assert "SEC EDGAR + latest market price" in out
    assert "| Latest price | $50.00 | 2026-12-23 | configured market vendor |" in out
    assert "| Market capitalization | $250.00B |" in out
    assert "| Enterprise value (approx.) | $270.00B |" in out
    assert "| P/E | 25.00x |" in out
    assert "| P/S | 2.50x |" in out
    assert "| P/B | 4.17x |" in out
    assert "| EV/Sales | 2.70x |" in out
    assert "| FCF yield | 4.00% |" in out
    assert "| Earnings yield | 4.00% |" in out


def _quarterly_facts():
    filed = "2026-10-22"

    def duration(tag, value):
        return {
            tag: {"units": {"USD": [{
                "start": "2026-07-01", "end": "2026-09-30", "val": value,
                "filed": filed, "form": "10-Q",
            }]}}
        }

    def instant(tag, value, unit="USD"):
        return {
            tag: {"units": {unit: [{
                "end": "2026-09-30", "val": value, "filed": filed, "form": "10-Q",
            }]}}
        }

    us_gaap = {}
    us_gaap.update(duration("RevenueFromContractWithCustomerExcludingAssessedTax", 10e9))
    us_gaap.update(duration("NetIncomeLoss", 1e9))
    us_gaap.update(duration("OperatingIncomeLoss", 1.5e9))
    us_gaap.update({"EarningsPerShareDiluted": {"units": {"USD/shares": [{
        "start": "2026-07-01", "end": "2026-09-30", "val": 0.5,
        "filed": filed, "form": "10-Q",
    }]}}})
    us_gaap.update(duration("NetCashProvidedByUsedInOperatingActivities", 3e9))
    us_gaap.update(duration("PaymentsToAcquirePropertyPlantAndEquipment", 1e9))
    us_gaap.update(instant("Liabilities", 40e9))
    us_gaap.update(instant("CashAndCashEquivalentsAtCarryingValue", 10e9))
    us_gaap.update(instant("StockholdersEquity", 50e9))
    us_gaap.update(instant("CommonStockSharesOutstanding", 2e9, unit="shares"))
    return {"facts": {"us-gaap": us_gaap, "dei": {}}}


def test_derived_fundamentals_uses_latest_quarter_when_no_annual_exists(monkeypatch):
    monkeypatch.setattr(sec_edgar, "cik_for", lambda ticker: "0001234567")
    monkeypatch.setattr(sec_edgar, "_cached_json", lambda url, name: _quarterly_facts())
    monkeypatch.setattr(derived_fundamentals, "_latest_price", lambda ticker, day: (40.0, "2026-12-23"))
    out = derived_fundamentals.get_fundamentals("SPCX", "2026-12-24")
    assert "Basis: latest reported quarter (ratios annualized x4 run-rate, not TTM)" in out
    assert "| Revenue (latest quarter) | $10.00B | 2026-09-30 | SEC EDGAR |" in out
    assert "| Market capitalization | $80.00B |" in out
    assert "| P/E (run-rate) | 20.00x |" in out
    assert "| P/S (run-rate) | 2.00x |" in out
    assert "| EV/Sales (run-rate) | 2.75x |" in out
    assert "| FCF yield (run-rate) | 10.00% |" in out


def test_derived_fundamentals_without_price_leaves_ratios_na(monkeypatch, sec_fixture):
    monkeypatch.setattr(derived_fundamentals, "_latest_price", lambda ticker, day: None)
    out = derived_fundamentals.get_fundamentals("SPCX", "2026-12-24")
    assert "| Latest price | n/a |" in out
    assert "| P/E | n/a |" in out
    assert "| Market capitalization | n/a |" in out
    assert "Revenue (annual) | $100.00B" in out


def test_derived_fundamentals_non_us_filer_raises(monkeypatch):
    monkeypatch.setattr(sec_edgar, "cik_for", lambda ticker: None)
    with pytest.raises(NoMarketDataError):
        derived_fundamentals.get_fundamentals("0700.HK", "2026-12-24")


def test_derived_fundamentals_no_facts_raises(monkeypatch):
    monkeypatch.setattr(sec_edgar, "cik_for", lambda ticker: "0001234567")
    monkeypatch.setattr(sec_edgar, "_cached_json", lambda url, name: {"facts": {"us-gaap": {}}})
    with pytest.raises(NoMarketDataError):
        derived_fundamentals.get_fundamentals("SPCX", "2026-12-24")


def test_router_uses_derived_fundamentals_for_sec_edgar():
    assert (
        router.VENDOR_METHODS["get_fundamentals"]["sec_edgar"]
        is derived_fundamentals.get_fundamentals
    )
