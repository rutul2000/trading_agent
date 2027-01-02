# Stored NSE portfolio research pipeline

## Endpoint

`POST /api/quantitative/portfolio/research-stored`

This read-only workflow joins constrained portfolio construction with historical risk assessment using locally stored NSE daily equity candles.

## Request contract

- `candidates`: 1–50 unique NSE equity symbols with `side`, `sector`, `expected_return_pct`, `volatility_pct`, and `confidence`.
- `capital`: positive research capital amount.
- `limit`: 21–2,000 stored daily candles per candidate (default 252).
- `max_age_hours`: freshness limit (default 72 hours).
- Construction controls: gross/net exposure, per-position, sector and absolute pairwise-correlation caps.
- Risk controls: annualized volatility, drawdown, historical stress loss, turnover-based liquidation days, and derivatives margin utilization thresholds.

## Workflow

1. Normalize and validate unique NSE equity symbols.
2. Read each candidate's independently stored daily candles from the local database.
3. Reject insufficient/stale history, malformed OHLCV, duplicate or out-of-order timestamps, and any cross-symbol timestamp-grid mismatch.
4. Calculate pairwise Pearson correlations from simple daily close returns. Zero-variance pairs fail closed rather than being treated as uncorrelated.
5. Run the existing deterministic constrained portfolio constructor using caller-supplied expected return, volatility, confidence and sector metadata plus candle-derived correlations.
6. If no candidate is allocated, return `no_allocations` and skip risk assessment.
7. Assess only the selected allocations using the existing stored equity portfolio risk gateway.

## Interpretation and safety

- Candidate expected return, volatility, confidence, side and sector remain caller-supplied and unauthenticated. Confidence is not a calibrated probability.
- Correlation and risk diagnostics are historical, not forecasts; the risk assessment is not a replacement for an untouched out-of-sample portfolio backtest.
- The constructor remains a transparent greedy heuristic, not a mean-variance optimizer.
- Stored history is not resampled, forward-filled or silently intersected.
- No strategy is selected, no order quantity is calculated, and no rebalancing or broker operation occurs.
- A passing research risk assessment is not investment advice or permission to execute.
- Paper trading remains enabled; live execution and execution permission remain disabled.
