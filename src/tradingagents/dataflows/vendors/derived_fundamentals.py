"""Derived fundamentals: SEC EDGAR point-in-time statements + latest market price.

Alpha Vantage's profile/valuation endpoint is premium on free plans, and Yahoo
is rate limited on shared IPs. The SEC EDGAR statements (revenue, net income,
cash flow, balance sheet, diluted EPS, share count) are available without a key
and are point-in-time. This module derives the common valuation ratios locally
from those annual facts plus the latest close from the configured market-data
vendor chain. It never invents missing inputs: ratios that need an absent input
are reported as ``n/a`` with the reason.

It is exposed as the ``sec_edgar`` implementation of ``get_fundamentals``; the
router's configured chain (e.g. ``sec_edgar,alpha_vantage``) therefore uses it
first and falls back to Alpha/yfinance for non-US filers.
"""

from __future__ import annotations

import csv
from datetime import datetime, timedelta
from io import StringIO

from tradingagents.dataflows.errors import NoMarketDataError
from tradingagents.dataflows.vendors import sec_edgar as sec


def _latest_price(ticker: str, as_of_date: str) -> tuple[float, str] | None:
    """Latest close on or before ``as_of_date`` from the configured market chain."""
    from tradingagents.dataflows.router import route_to_vendor

    as_of = datetime.strptime(as_of_date, "%Y-%m-%d")
    start = (as_of - timedelta(days=20)).strftime("%Y-%m-%d")
    try:
        raw = route_to_vendor("get_stock_data", ticker, start, as_of_date)
    except Exception:
        return None
    if not isinstance(raw, str) or not raw.strip():
        return None
    if raw.lstrip().startswith(("DATA_UNAVAILABLE", "NO_DATA_AVAILABLE")):
        return None
    lines = [line for line in raw.splitlines() if not line.lstrip().startswith("#")]
    if len(lines) < 2:
        return None
    try:
        reader = csv.DictReader(StringIO("\n".join(lines)))
        rows = [row for row in reader if row]
    except Exception:
        return None
    if not rows:
        return None
    last = rows[-1]
    close_key = next((key for key in last if key and key.strip().lower() == "close"), None)
    date_key = next(
        (key for key in last if key and key.strip().lower() in {"timestamp", "date"}), None
    )
    if close_key is None:
        return None
    try:
        close = float(str(last[close_key]).replace(",", ""))
    except (TypeError, ValueError):
        return None
    if close != close or close <= 0:
        return None
    day = str(last.get(date_key, ""))[:10] if date_key else ""
    return close, day


def _pick_latest(values: dict[tuple[str, int], float]) -> tuple[str, int, float]:
    end = max(day for day, _index in values)
    index = min(idx for day, idx in values if day == end)
    return end, index, values[(end, index)]


def _latest_annual(facts: dict, kind: str, as_of_date: str) -> dict[str, tuple[float, str, str]]:
    us_gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    out: dict[str, tuple[float, str, str]] = {}
    for label, tags in sec._STATEMENTS[kind]:
        values, unit = sec._as_of(
            us_gaap, tags, as_of_date, (sec._SPANS["annual"],), sec._ANNUAL_FORMS
        )
        if values:
            end, _index, value = _pick_latest(values)
            out[label] = (value, unit, end)
    return out


def _latest_quarterly(facts: dict, kind: str, as_of_date: str) -> dict[str, tuple[float, str, str]]:
    us_gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    spans = (sec._SPANS["quarterly"], *((low, high) for low, high, _ in sec._YEAR_TO_DATE))
    out: dict[str, tuple[float, str, str]] = {}
    for label, tags in sec._STATEMENTS[kind]:
        values, unit = sec._as_of(us_gaap, tags, as_of_date, spans, ())
        if values:
            end, _index, value = _pick_latest(values)
            out[label] = (value, unit, end)
    return out


def _latest_statement(
    facts: dict, kind: str, as_of_date: str, basis: str
) -> dict[str, tuple[float, str, str]]:
    if basis == "annual":
        return _latest_annual(facts, kind, as_of_date)
    return _latest_quarterly(facts, kind, as_of_date)


def _latest_shares(facts: dict, as_of_date: str) -> tuple[float, str] | None:
    us_gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    quarterly_spans = (
        sec._SPANS["quarterly"],
        *((low, high) for low, high, _ in sec._YEAR_TO_DATE),
    )
    candidates: list[tuple[dict, tuple[str, ...], tuple, tuple[str, ...]]] = [
        (us_gaap, ("CommonStockSharesOutstanding", "CommonStockSharesIssued"), (), ()),
        (
            us_gaap,
            ("WeightedAverageNumberOfDilutedSharesOutstanding",),
            quarterly_spans,
            (),
        ),
        (
            (facts.get("facts") or {}).get("dei") or {},
            ("EntityCommonStockSharesOutstanding",),
            (),
            (),
        ),
    ]
    for source, tags, spans, forms in candidates:
        values, _unit = sec._as_of(source, tags, as_of_date, spans, forms)
        if values:
            end, _index, value = _pick_latest(values)
            if value > 0:
                return value, end
    return None


def _usd(value: float) -> str:
    sign = "-" if value < 0 else ""
    magnitude = abs(value)
    if magnitude >= 1e9:
        return f"{sign}${magnitude / 1e9:.2f}B"
    if magnitude >= 1e6:
        return f"{sign}${magnitude / 1e6:.2f}M"
    if magnitude >= 1e3:
        return f"{sign}${magnitude / 1e3:.2f}K"
    return f"{sign}${magnitude:.2f}"


def _ratio(value: float | None, *, kind: str = "x") -> str:
    if value is None or value != value:
        return "n/a"
    if kind == "pct":
        return f"{value * 100:.2f}%"
    return f"{value:.2f}x"


def get_fundamentals(ticker: str, curr_date: str | None = None) -> str:
    """Derived profile/valuation block from point-in-time SEC facts and latest price."""
    as_of_date = curr_date or datetime.now().strftime("%Y-%m-%d")
    cik = sec.cik_for(ticker)
    if cik is None:
        raise NoMarketDataError(ticker, ticker, "not a US SEC filer")
    facts = sec._cached_json(sec._FACTS_URL.format(cik=cik), f"CIK{cik}.json")
    # Mature filers have annual statements; newly listed companies (e.g. SPCX in
    # 2026) may have only quarterly 10-Qs. Prefer annual; otherwise use the latest
    # reported quarter and label ratios as annualized run-rate, never as TTM.
    basis = "annual" if _latest_annual(facts, "income_statement", as_of_date) else "quarterly"
    income = _latest_statement(facts, "income_statement", as_of_date, basis)
    balance = _latest_statement(facts, "balance_sheet", as_of_date, basis)
    cashflow = _latest_statement(facts, "cashflow", as_of_date, basis)
    if not income and not balance and not cashflow:
        raise NoMarketDataError(
            ticker, ticker, f"no {basis} SEC facts filed by {as_of_date}"
        )
    annualization = 1 if basis == "annual" else 4
    basis_label = "annual" if basis == "annual" else "latest reported quarter (ratios annualized x4 run-rate, not TTM)"
    suffix = "" if basis == "annual" else " (run-rate)"
    period_word = "annual" if basis == "annual" else "latest quarter"

    def value_of(source: dict[str, tuple[float, str, str]], label: str) -> float | None:
        item = source.get(label)
        return item[0] if item else None

    revenue = value_of(income, "Revenue")
    net_income = value_of(income, "Net Income")
    operating_income = value_of(income, "Operating Income")
    eps = value_of(income, "Diluted EPS")
    ocf = value_of(cashflow, "Operating Cash Flow")
    capex = value_of(cashflow, "Capital Expenditure")
    liabilities = value_of(balance, "Total Liabilities")
    cash = value_of(balance, "Cash and Equivalents")
    equity = value_of(balance, "Stockholders Equity")
    fcf = (ocf - abs(capex)) if (ocf is not None and capex is not None) else None

    price_info = _latest_price(ticker, as_of_date)
    shares_info = _latest_shares(facts, as_of_date)
    price = price_info[0] if price_info else None
    price_date = price_info[1] if price_info else ""
    shares = shares_info[0] if shares_info else None
    shares_date = shares_info[1] if shares_info else ""

    market_cap = price * shares if (price is not None and shares and shares > 0) else None
    enterprise_value = (
        market_cap + liabilities - cash
        if (market_cap is not None and liabilities is not None and cash is not None)
        else None
    )
    eps_basis = eps
    if eps_basis is None and net_income is not None and shares and shares > 0:
        eps_basis = net_income / shares
    revenue_run = revenue * annualization if revenue is not None else None
    net_income_run = net_income * annualization if net_income is not None else None
    fcf_run = fcf * annualization if fcf is not None else None
    eps_run = eps_basis * annualization if eps_basis is not None else None

    lines = [
        f"# Derived fundamentals for {ticker.upper()} (SEC EDGAR + latest market price)",
        f"# As of: {as_of_date}",
        f"# Basis: {basis_label}",
        "# Locally derived from point-in-time SEC facts and the latest configured-vendor close;",
        "# no vendor profile/valuation endpoint is required. Missing inputs are reported as n/a, never estimated.",
        "",
        "## Inputs",
        "",
        "| Field | Value | Period / Date | Source |",
        "|---|---:|---|---|",
        f"| Latest price | {f'${price:.2f}' if price is not None else 'n/a'} | {price_date or 'n/a'} | configured market vendor |",
        f"| Shares outstanding | {f'{shares:,.0f}' if shares else 'n/a'} | {shares_date or 'n/a'} | SEC EDGAR |",
        f"| Revenue ({period_word}) | {_usd(revenue) if revenue is not None else 'n/a'} | {income.get('Revenue', (0, '', 'n/a'))[2]} | SEC EDGAR |",
        f"| Net income ({period_word}) | {_usd(net_income) if net_income is not None else 'n/a'} | {income.get('Net Income', (0, '', 'n/a'))[2]} | SEC EDGAR |",
        f"| Operating income ({period_word}) | {_usd(operating_income) if operating_income is not None else 'n/a'} | {income.get('Operating Income', (0, '', 'n/a'))[2]} | SEC EDGAR |",
        f"| Diluted EPS ({period_word}) | {f'${eps:.2f}' if eps is not None else 'n/a'} | {income.get('Diluted EPS', (0, '', 'n/a'))[2]} | SEC EDGAR |",
        f"| Operating cash flow ({period_word}) | {_usd(ocf) if ocf is not None else 'n/a'} | {cashflow.get('Operating Cash Flow', (0, '', 'n/a'))[2]} | SEC EDGAR |",
        f"| Capital expenditure ({period_word}) | {_usd(capex) if capex is not None else 'n/a'} | {cashflow.get('Capital Expenditure', (0, '', 'n/a'))[2]} | SEC EDGAR |",
        f"| Free cash flow ({period_word}) | {_usd(fcf) if fcf is not None else 'n/a'} | same period | derived (OCF - capex) |",
        f"| Total liabilities | {_usd(liabilities) if liabilities is not None else 'n/a'} | {balance.get('Total Liabilities', (0, '', 'n/a'))[2]} | SEC EDGAR |",
        f"| Cash and equivalents | {_usd(cash) if cash is not None else 'n/a'} | {balance.get('Cash and Equivalents', (0, '', 'n/a'))[2]} | SEC EDGAR |",
        f"| Stockholders equity | {_usd(equity) if equity is not None else 'n/a'} | {balance.get('Stockholders Equity', (0, '', 'n/a'))[2]} | SEC EDGAR |",
        "",
        "## Derived valuation metrics",
        "",
        "| Metric | Value | Basis |",
        "|---|---:|---|",
        f"| Market capitalization | {_usd(market_cap) if market_cap is not None else 'n/a'} | latest price x SEC shares |",
        f"| Enterprise value (approx.) | {_usd(enterprise_value) if enterprise_value is not None else 'n/a'} | market cap + total liabilities - cash |",
        f"| P/E{suffix} | {_ratio(price / eps_run if (price is not None and eps_run and eps_run > 0) else None)} | price / diluted EPS |",
        f"| P/S{suffix} | {_ratio(market_cap / revenue_run if (market_cap is not None and revenue_run and revenue_run > 0) else None)} | market cap / revenue |",
        f"| P/B | {_ratio(market_cap / equity if (market_cap is not None and equity and equity > 0) else None)} | market cap / stockholders equity |",
        f"| EV/Sales{suffix} | {_ratio(enterprise_value / revenue_run if (enterprise_value is not None and revenue_run and revenue_run > 0) else None)} | EV / revenue |",
        f"| FCF yield{suffix} | {_ratio(fcf_run / market_cap if (fcf_run is not None and market_cap and market_cap > 0) else None, kind='pct')} | FCF / market cap |",
        f"| Earnings yield{suffix} | {_ratio(net_income_run / market_cap if (net_income_run is not None and market_cap and market_cap > 0) else None, kind='pct')} | net income / market cap |",
        "",
        "Notes: ratios use the latest filed annual figures when available, otherwise the latest reported",
        "quarter annualized x4 as a run-rate (not TTM); EV is an approximation; negative or missing inputs",
        "yield n/a. Use the SEC statements for quarterly and balance-sheet detail.",
        "",
    ]
    return "\n".join(lines)


__all__ = ["get_fundamentals"]
