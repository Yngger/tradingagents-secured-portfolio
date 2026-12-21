# Paper-portfolio evaluation methodology

The offline evaluator (`src/tradingagents/evaluation/paper.py`) answers a narrow
question: *given a dated sequence of ratings and a dated price series, what
happens to a small long-only book under transparent rules?* It is not a broker
simulator and not evidence of future performance.

## 1. Rules

| Rule | Value | Rationale |
|---|---|---|
| Execution time | Open of the first bar strictly after the decision date | Avoids lookahead |
| Unusable decisions | Ignored and counted | Dates outside the bar window cannot be filled |
| Position mapping | Buy → full cap; Overweight → half cap; Hold → keep; Underweight/Sell → cash; REVIEW → no trade | Matches guardrail semantics for a usable decision |
| Position cap | 10% of equity at execution open (configurable) | Conservative exposure limit |
| Costs | 5 bps on traded notional (configurable) | Explicit friction |
| Units | Fractional | Arithmetic independent of share price |
| Borrowing/shorting | Not allowed | A rating is not a borrow instruction |
| Directional hit rate | Forward close return over the next 5 bars matches call direction | Transparent definition reported with call count |

## 2. Metrics

- **Total return**: `final_equity / initial_capital − 1`.
- **CAGR**: annualised using 252 trading bars.
- **Annualised volatility**: sample std of daily returns × √252.
- **Sharpe ratio** (risk-free 0): mean daily return / std daily return × √252.
- **Max drawdown**: largest peak-to-trough decline.
- **Calmar ratio**: CAGR / max drawdown.
- **Turnover**: total traded notional / initial capital.
- **Excess return**: strategy total return − buy-and-hold from first open to last close.
- **Safety counters**: decisions total/applied/ignored, `REVIEW` blocked,
  directional calls, hit rate.

Output: JSON + Markdown from `scripts/run_evaluation.py`.

## 3. Reproducible demo result

```sh
python scripts/run_evaluation.py --demo --bars 252 --seed 42
```

Data: deterministic synthetic weekday prices (seed 42) — **not real market
data**. Decisions: a transparent 5-day momentum rule sampled every 5 bars with a
periodic `REVIEW`. Latest run (`docs/evaluation/results/`):

| Metric | Value |
|---|---|
| Bars | 252 |
| Initial capital / final equity | 100,000.00 / 101,759.04 |
| Total return | +1.76% |
| Benchmark buy-and-hold | +47.94% |
| Excess return | −46.18% |
| Annualised volatility | 1.30% |
| Sharpe ratio | 1.34 |
| Max drawdown | 0.72% |
| Trades / turnover | 41 / 2.42× |
| Directional hit rate | 55.56% (45 calls) |
| Decisions | 50 total, 48 applied, **2 REVIEW blocked**, 0 ignored |

The book has low volatility and underperforms buy-and-hold because the 10%
position cap keeps most capital in cash during a rising synthetic series — a
property of the sizing rule, reported transparently.

## 4. Evaluating real runs

Export a CSV with `date,open,close` and a JSON list of
`{"date": "YYYY-MM-DD", "rating": "Buy|Overweight|Hold|Underweight|Sell|REVIEW"}`
decisions, then:

```sh
python scripts/run_evaluation.py --prices prices.csv --decisions decisions.json
```

Validation rejects missing columns, unsorted/duplicate dates, non-positive
prices and non-canonical ratings.

## 5. Limitations

- Synthetic demo is a simulator check, not model performance.
- Constant bps cost only; no borrow, dividends or corporate actions.
- Hit rate is one descriptive definition over a fixed horizon.
- No statistical significance claim on small samples.
