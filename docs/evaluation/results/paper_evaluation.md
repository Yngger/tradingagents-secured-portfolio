# Synthetic demo evaluation (deterministic momentum rule, not LLM alpha)

- Bars evaluated: 252
- Initial capital: 100,000.00
- Final equity: 101,759.04
- Total return: +1.76% (benchmark +47.94%, excess -46.18%)
- CAGR: +1.76%
- Annualised volatility: 1.30%
- Sharpe ratio: 1.34
- Max drawdown: 0.72%
- Calmar ratio: 2.44
- Trades: 41 · turnover 2.42x · hit rate +55.56% (45 directional calls)
- Decisions: 50 total · 48 applied · 2 REVIEW blocked · 0 ignored

Notes:
- Decisions execute at the next bar's open; no same-bar or look-ahead execution.
- Long-only; Underweight and Sell target cash, Hold keeps the current position.
- REVIEW is blocked and never traded.
- Costs: 5 bps on traded notional; fractional units allowed.
