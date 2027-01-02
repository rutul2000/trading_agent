# Stored NSE Multi-Symbol Research Lifecycle

## Endpoint

`POST /api/quantitative/stored/multi-symbol-research-lifecycle`

Runs the stored multi-symbol research runner and then applies the existing chronological research lifecycle to its complete synchronized trial matrix.

## Request

- `symbols`: 2–5 NSE equity symbols; unqualified names are normalized to `NSE:<SYMBOL>`.
- `variants`: 1–4 registered research strategy variants.
- `limit`: 100–300 stored daily candles per symbol (default 250).
- `max_age_hours`: freshness threshold (default 72).
- `holdout_fraction`: chronological final holdout fraction, 10–40% (default 20%).
- `fold_count`: 2–8 non-overlapping development folds (default 4).
- Optional exact-grid `benchmark_returns` can enable paired benchmark-relative and active-return bootstrap diagnostics.
- Bootstrap settings are bounded and deterministic by default.

## Workflow and safeguards

1. Read independently stored NSE daily candles only.
2. Reject missing history and stale latest candles.
3. Require exact timestamp-grid equality and valid OHLCV across symbols; do not resample, forward-fill, or silently intersect sessions.
4. Register each symbol/strategy pair as a separate trial in one experiment.
5. Pass the complete synchronized matrix once to the lifecycle evaluator.
6. Evaluate each trial on chronological development folds and a separately reported final holdout.
7. Run PBO only when the matrix exactly covers the complete registered trial universe, all trials are terminal, and the development grid supports valid CSCV slices.
8. Defer DSR until a human-governed selection; no automatic winner is selected.

## Interpretation limits

This is a research lifecycle across symbol/strategy trials, not a portfolio backtest. It does not combine symbol returns into allocations, simulate portfolio constraints, or establish profitability. The underlying strategy runner still uses simplified fee/slippage basis-point assumptions; statutory Indian charges, market impact, and realistic intrabar execution remain separate validation work. Stored NSE keys and payload digests identify data inputs but do not authenticate their upstream source.

Paper trading remains enabled, live execution remains disabled, and execution permission remains false.
