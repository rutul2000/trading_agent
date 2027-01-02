# Unified multi-strategy research runner

## Endpoint

`POST /api/quantitative/research-run`

The runner evaluates 1–30 variants against one caller-supplied OHLCV candle payload. Every signal is computed using completed bars only and applied to the immediately following close-to-close return. The resulting per-trial series share the same UTC timestamp grid and can be assembled directly into synchronized diagnostic observations.

Example request:

```json
{
  "symbol": "RELIANCE",
  "timeframe": "5minute",
  "candles": [],
  "variants": [
    {"strategy": "ensemble", "fee_bps": 10, "slippage_bps": 5},
    {"strategy": "trend_momentum", "fee_bps": 10, "slippage_bps": 5},
    {"strategy": "breakout_structure", "fee_bps": 10, "slippage_bps": 5}
  ],
  "code_revision": "caller-declared-revision"
}
```

At least 100 candles are required. Supported strategy identifiers are:

- `ensemble`
- `trend_momentum`
- `mean_reversion`
- `breakout_structure`
- `volatility_expansion`
- `volume_flow`

A variant is uniquely fingerprinted by strategy identifier, fee basis points, slippage basis points, symbol, timeframe, candle-payload digest, and caller-declared code revision. Duplicate variants in one request are rejected. Re-running a previously registered variant creates a new run attempt while reusing its immutable trial identity.

## Return alignment and execution convention

For each eligible completed bar, the strategy action is applied to the next close-to-close return. The runner emits a common UTC timestamp array and a map of trial IDs to `[{timestamp, return_pct}]` observations. It checks that every variant has the same number of observations. This structure is suitable for building the synchronized rows required by CSCV/PBO and benchmark-relative analysis, once benchmark returns are supplied on the same grid.

Costs are currently simplified round-trip basis-point assumptions applied to absolute position changes. The output is not a statutory NSE cost estimate or an intrabar fill simulation. It excludes market impact, partial fills, taxes, funding, instrument lot sizes and portfolio constraints. Sharpe and Sortino are unannualized. Do not annualize unless observations are equally spaced and the correct period convention is known.

## Registry and failure handling

Every variant is registered in the durable experiment/trial registry and receives a distinct immutable run attempt. Completed and failed attempts are persisted. The runner does not automatically select, reject, or discard a trial. It does not silently choose a winner, fit ML models, fetch market data, modify candle history, or place orders.

The payload SHA-256 digest identifies submitted content but does not authenticate its upstream source. The code revision is caller-declared and is not independently verified. A future controlled runner should capture trusted repository revision and verified data-provider provenance at the orchestration boundary.

## Current boundary and next work

This is the first unified execution and synchronized-return layer, not the complete research automation pipeline. The next increment should automate chronological walk-forward folds and a separate untouched holdout for each variant, construct synchronized benchmark-relative observations, run fold-aware bootstrap/PBO/DSR only after complete trial-universe coverage, and persist each diagnostic snapshot. Robust candidate comparison must consider net expectancy, drawdown, turnover, regime stability, sample size and uncertainty. No diagnostic should automatically authorize live execution.

Paper trading remains enabled; live execution remains disabled.
