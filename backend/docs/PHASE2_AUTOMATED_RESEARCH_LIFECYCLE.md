# Automated research lifecycle

## Endpoint

`POST /api/quantitative/research-lifecycle`

This endpoint runs the registered multi-strategy research runner and then partitions each synchronized trial return series chronologically:

1. The development segment is split into 2–8 non-overlapping, chronological out-of-sample reporting folds.
2. The final 10–40% of observations is held out and reported separately. It is excluded from development-fold benchmark/bootstrap/PBO diagnostics.
3. Per-trial walk-forward fold and separate holdout reports are computed by the backend and appended to the experiment registry.
4. If a synchronized benchmark return series is supplied on the exact same UTC timestamp grid, paired benchmark-relative metrics and fold-aware active-return bootstrap reports are also persisted.
5. PBO/CSCV is persisted only when the current return matrix exactly covers every registered trial in the experiment, every trial has a terminal status, and the development sample can be divided into four or eight equal contiguous slices of at least two observations.

Example request shape:

```json
{
  "symbol": "RELIANCE",
  "timeframe": "5minute",
  "candles": [],
  "variants": [
    {"strategy": "ensemble", "fee_bps": 10, "slippage_bps": 5},
    {"strategy": "trend_momentum", "fee_bps": 10, "slippage_bps": 5}
  ],
  "holdout_fraction": 0.2,
  "fold_count": 4,
  "periods_per_year": 252,
  "benchmark_returns": [
    {"timestamp": "2026-01-01T09:20:00+00:00", "return_pct": 0.01}
  ],
  "block_length": 5,
  "bootstrap_samples": 1000,
  "bootstrap_seed": 7
}
```

The benchmark list must contain exactly one return per strategy timestamp, in identical order. Returns are percentage points per observation and should use the same period boundary and currency as the strategy series.

## Interpretation and safeguards

- Strategy signals are generated from completed bars and applied to the following close-to-close return by the underlying runner. This lifecycle partitions that causal replay; it does not fit or retune models inside folds.
- Fold metrics are descriptive chronological out-of-sample summaries. They do not prove that a caller has not inspected the holdout or used it for prior selection.
- The holdout is not included in fold-level benchmark-relative, bootstrap, or PBO diagnostics.
- PBO is skipped rather than weakened when the experiment contains additional registered trials that are absent from the current synchronized matrix.
- DSR is deliberately deferred. It requires exactly one human-governed selected trial and terminal statuses for every other registered trial. No winner is selected automatically.
- Benchmark-relative and active-return bootstrap diagnostics require benchmark returns. Without them, those diagnostics are omitted.
- Caller-supplied benchmark data, strategy data provenance and code revision are not independently authenticated.
- Bootstrap uncertainty depends on the supplied block length and sample count; sensitivity analysis is still required.
- This is research orchestration, not a production execution or profitability guarantee.

Paper trading remains enabled; live execution remains disabled. No broker order or other write operation is invoked.
