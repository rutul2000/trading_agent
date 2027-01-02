# Stored NSE multi-symbol research runner

## Endpoint

`POST /api/quantitative/stored/multi-symbol-research`

Example request:

```json
{
  "symbols": ["RELIANCE", "INFY", "HDFCBANK"],
  "variants": [
    {"strategy": "ensemble", "fee_bps": 10, "slippage_bps": 5},
    {"strategy": "trend_momentum", "fee_bps": 10, "slippage_bps": 5}
  ],
  "limit": 250,
  "max_age_hours": 72
}
```

## Data contract

- Daily timeframe only, using exact exchange-qualified `NSE:<SYMBOL>` rows from the local candles database.
- Supports 2–10 unique symbols, 100–500 candles per symbol, and 1–6 strategy variants.
- Every symbol must have the exact same chronological timestamp grid. Missing sessions are rejected; no date intersection, forward-fill, resampling, or synthetic data.
- OHLCV values must be finite, prices positive, volume non-negative, and OHLC relationships internally consistent.
- Each symbol's latest candle must satisfy the requested freshness limit.

## Research behavior

- Runs the existing unified multi-strategy runner independently for each symbol, reusing one experiment registry ID.
- Each symbol/strategy pair remains its own registered trial with its own return series.
- Combines the per-symbol trial series into one exact-aligned matrix for downstream lifecycle diagnostics.
- It does not average symbols, generate portfolio allocations, rank candidates, or select a winning strategy.
- Signals remain causal: completed-bar signal applied to the next close-to-close return.
- Fee and slippage assumptions remain simplified basis-point costs, not full Indian statutory cost and market-impact modelling.

## Safety

- Research-only; paper trading remains enabled, live execution remains disabled, and execution permission remains false.
- NSE-qualified storage keys identify the local database namespace but do not independently authenticate upstream candle provenance.
- This is not a portfolio backtest. Portfolio aggregation and risk validation remain separate downstream steps.
