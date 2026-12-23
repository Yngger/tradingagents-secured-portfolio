# NVDA Technical Analysis — November 19, 2026

## Verification and data-quality note

`get_verified_market_snapshot` was called for NVDA on 2026-11-19 but returned `DATA_UNAVAILABLE` because the snapshot vendor was rate-limited. Therefore, the exact OHLCV and indicator values below are taken from `get_stock_data` and `get_indicators` and could not be independently cross-checked against the verified snapshot. No conflicting snapshot values were available.

Also unavailable from the indicator vendor:
- `macd` and `macds`: `DATA_UNAVAILABLE` due to vendor rate/premium limits.
- `vwma`: `NO_DATA_AVAILABLE` — no configured vendor serves this indicator for NVDA.

I have not estimated or fabricated those missing values. The analysis therefore relies on the available trend, momentum, volatility, and raw-volume data.

The selected indicator set covers trend, momentum, volatility, and volume without unnecessary duplication: `close_10_ema`, `close_50_sma`, `close_200_sma`, `rsi`, `atr`, plus attempted `macd`, `macds`, and `vwma`.

---

## 1. Price action: a severe, high-volume breakdown

NVDA’s latest reported session on 2026-11-19 was:

- Open: **152.915**
- High: **158.1301**
- Low: **145.71**
- Close: **145.98**
- Volume: **322.94 million**

That close is the lowest close in the provided 2026 dataset. It is also approximately **39% below the October 6 close of 239.24**, showing that the decline has moved well beyond a normal pullback.

The sequence since early November is particularly weak:

- November 11 close: **173.73**
- November 12 open: **151.005**, low **148.80**, close **166.19**, volume **747.7 million**
- November 13 close: **162.85**
- November 16 close: **156.14**
- November 17 close: **155.46**
- November 18 close: **150.96**
- November 19 close: **145.98**

NVDA has now posted **five consecutive lower closes from November 13 through November 19**. The November 12 session was notable: after a large gap down from the prior close, NVDA recovered intraday to close at 166.19 on the largest volume in the dataset. However, that rebound did not follow through. The November 13 session reached a high of 170.00 but closed at 162.85, and selling resumed afterward.

That failed high-volume recovery is an important nuance. Heavy volume can sometimes indicate capitulation and a tradable bottom, but here the subsequent failure to hold the rebound suggests persistent supply rather than confirmed accumulation.

The November 19 close was also very near the session low: the close of 145.98 was only 0.27 points above the low of 145.71, while the session range was 12.42 points. That is a weak close and indicates sellers remained in control into the end of the day.

---

## 2. Trend indicators: bearish and still deteriorating

### Short-term trend: `close_10_ema`

The 10 EMA was **164.1132** on November 19, down from **232.2266** on October 7. NVDA’s close of 145.98 is approximately **11% below** the 10 EMA.

This is a steep, well-established short-term downtrend. Price has remained below the falling 10 EMA during the worst of the selloff. At the same time, the large gap below the 10 EMA means NVDA is short-term stretched; a violent countertrend bounce is possible, but the trend itself has not stabilized.

### Medium-term trend: `close_50_sma`

The 50 SMA was **208.5120** on November 19, down from **222.7205** on October 14. NVDA is approximately **30% below** the 50 SMA.

This is a major deterioration. The 50 SMA is falling steadily, and price is far below it. For trend-following traders, the burden of proof remains on the bulls until price can at least reclaim the falling 10 EMA and eventually stabilize closer to the 50 SMA.

### Long-term trend: `close_200_sma`

The 200 SMA was **202.9785** on November 19, versus **202.0394** on October 14. NVDA is approximately **28% below** the 200 SMA.

Importantly, the 50 SMA is still above the 200 SMA — **208.51 versus 202.98**, a spread of about **5.53 points**. That means a death cross has not yet occurred. However, the spread has narrowed dramatically from **20.68 points on October 14** to **5.53 points on November 19**, primarily because the 50 SMA has fallen while the 200 SMA has flattened.

The long-term trend signal therefore remains technically positive by the 50/200 alignment, but it is deteriorating quickly. A death cross would be another bearish confirmation if the selloff persists.

---

## 3. Momentum: deeply oversold, but not yet a reversal signal

### `rsi`

RSI was **19.6448** on November 19. It has closed below 30 for **nine consecutive sessions from November 9 through November 19**.

This is an extreme oversold reading. In a strong downtrend, however, RSI can remain below 30 for an extended period. Oversold is a condition, not a timing signal.

The most recent readings also show no confirmed bullish divergence:

- November 18: close **150.96**, RSI **21.1031**
- November 19: close **145.98**, RSI **19.6448**

Both price and RSI made lower readings. A reversal would be more credible if RSI began rising while price made a lower low, or if price reclaimed a short-term average while RSI recovered above 30.

### `macd` and `macds`

MACD and its signal line were unavailable from the vendor, so I cannot report a MACD crossover, histogram reading, or momentum divergence. This removes one confirmation tool, but the available evidence from price, moving averages, and RSI already describes a severe negative-momentum regime.

---

## 4. Volatility and risk: much wider daily ranges

### `atr`

ATR was **9.8598** on November 19. That is up from **5.8063 on October 6**, an increase of roughly **70%**.

At the current close of 145.98, one ATR is approximately **6.8% of the share price**. That is a very large normal daily movement. The November 19 high-to-low range alone was 12.42 points, or roughly 1.26 ATR.

This has direct implications for trading:

- Stops tighter than one ATR are highly vulnerable to ordinary noise.
- Position sizes should be reduced to account for the expanded volatility.
- Breakouts and breakdowns are more prone to whipsaw.
- Oversold bounces could be sharp and violent, but so could further downside continuation.

---

## 5. Volume: heavy participation, but no confirmed accumulation

The most significant volume observation is the **747.7 million shares on November 12**, the largest volume in the provided January 1–November 19 dataset. That session produced a large intraday recovery from the open, but the rebound failed over the following sessions.

Recent volume has remained elevated:

- November 17: **406.99 million**
- November 18: **349.79 million**
- November 19: **322.94 million**

Heavy volume during a decline can reflect capitulation, distribution, or both. Because the high-volume November 12 rebound did not hold, the evidence leans toward continued supply rather than a confirmed bottom. Since VWMA is unavailable, I cannot confirm whether volume-weighted price is above or below the current price; raw-volume analysis supports caution rather than a volume-based buy signal.

---

## 6. Trading interpretation and actionable scenarios

### Overall bias: bearish/defensive

The dominant evidence is bearish:

- Price is below the 10 EMA, 50 SMA, and 200 SMA.
- The 10 EMA and 50 SMA are falling.
- The 50/200 SMA spread is narrowing sharply.
- Price is making consecutive lower closes.
- The November 12 high-volume rebound failed.
- ATR is elevated, and RSI is deeply oversold.

However, two factors argue against chasing the downside aggressively at the current level:

- RSI at **19.64** is extremely oversold.
- Price is about **11% below the 10 EMA**, which is stretched and can produce sharp snapback rallies.

### Bearish continuation playbook

Traders already positioned short may consider using rallies toward the falling 10 EMA — currently around **164.11** — or the **156–166** area as potential areas to reassess risk rather than chasing at the current oversold level.

A break below the November 19 low of **145.71** would confirm continued downside momentum. Because the data provided does not contain a verified historical support level below that point, further downside targets cannot be reliably identified from this dataset alone.

### Stabilization or reversal playbook

For long-biased traders, the safer evidence would be:

1. A close back above the 10 EMA, currently around **164.11**
2. RSI recovering above **30**
3. Price reclaiming the **166.19** November 12 close
4. ATR beginning to contract
5. The 50 SMA’s decline slowing and the 50/200 spread stabilizing

Until those conditions appear, buying solely because RSI is below 20 would be a countertrend trade against a powerful, high-volume downtrend.

### Risk management

With ATR at **9.86**, NVDA is moving roughly 7% of its price in an average session. Stops and position sizes should reflect that. A stop significantly tighter than one ATR is likely to be hit by normal noise. Traders should also account for gap risk, given the large November 12 gap down from 173.73 to the 151.005 open.

---

## Bottom line

NVDA is in a severe, high-volatility downtrend. The October 6 close of 239.24 to the November 19 close of 145.98 represents a roughly 39% decline, and NVDA closed at the lowest level in the provided 2026 dataset. The failed high-volume rebound on November 12 and subsequent string of lower closes indicate that sellers remain in control.

The oversold RSI and large discount to the 10 EMA raise the probability of a sharp countertrend bounce, but there is not yet evidence of a durable reversal. The more prudent stance is defensive: wait for price to reclaim the 10 EMA and for RSI to recover above 30 before treating the downside as stabilized, while respecting the elevated ATR through smaller position sizes and wider risk buffers.

| Category | Indicator / Level | Latest value on 2026-11-19 | Interpretation | Actionable takeaway |
|---|---:|---:|---|---|
| Price | NVDA close | 145.98 | Lowest close in the provided 2026 dataset; near session low of 145.71 | Downside momentum remains intact; a close below 145.71 would reinforce continuation |
| Short-term trend | `close_10_ema` | 164.1132 | Price ~11% below a falling 10 EMA | Short-term stretched, but no confirmed reversal; reclaiming 164.11 would be an early stabilization signal |
| Medium-term trend | `close_50_sma` | 208.5120 | Price ~30% below the 50 SMA; 50 SMA falling | Medium-term trend is decisively bearish |
| Long-term trend | `close_200_sma` | 202.9785 | Price ~28% below the 200 SMA; 50/200 spread narrowed to 5.53 | Death-cross risk is rising, though the cross has not yet occurred |
| Momentum | `rsi` | 19.6448 | Nine consecutive closes below 30; deeply oversold | Oversold is not a buy signal; watch for RSI recovery above 30 or bullish divergence |
| Volatility | `atr` | 9.8598 | ~6.8% of price; up ~70% from October 6 | Use smaller positions and wider, ATR-aware stops |
| Volume | Raw volume | 322.94 million | Elevated participation; November 12’s 747.7 million was the dataset high, but its rebound failed | Heavy volume has not produced confirmed accumulation |
| Momentum confirmation | `macd` / `macds` | Unavailable | Vendor rate/premium limitation | Cannot confirm crossover or divergence; rely on price, EMA, and RSI evidence |
| Volume confirmation | `vwma` | Unavailable | No vendor data for NVDA | No volume-weighted mean claim can be made |
| Key upside reference | 150.96 / 156.14 / 166.19 / 164.11 | — | Prior closes and 10 EMA | Reclaiming these levels sequentially would indicate improving short-term tone |
| Key downside reference | 145.71 | — | November 19 low | A break below would signal continued downside momentum |