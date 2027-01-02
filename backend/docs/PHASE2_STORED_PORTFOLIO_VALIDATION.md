# Stored daily equity portfolio validation

## Endpoint

`POST /api/quantitative/portfolio/validate-stored`

This endpoint connects the constrained research portfolio output to the portfolio risk gateway using locally stored, exchange-qualified NSE daily equity candles.

Example request:

```json
{
  "allocations": [
    {"symbol": "NSE:RELIANCE", "side": "LONG", "target_notional": 50000},
    {"symbol": "NSE:INFY", "side": "SHORT", "target_notional": 25000}
  ],
  "capital": 100000,
  "limit": 252,
  "max_age_hours": 72
}
```

## Fail-closed data contract

- Daily timeframe only; no resampling or mixing intraday and daily data.
- Requires at least 21 candles per symbol (20 return observations).
- Requires identical timestamp grids for every holding. Missing sessions are rejected; no forward-fill or silent intersection.
- Rejects duplicate timestamps, invalid/non-positive closes, invalid/negative volume, non-positive average traded value and unsupported instrument types.
- Resolves unqualified symbols only to the exact `NSE:<SYMBOL>` stored key. Legacy unqualified/demo candle rows are not used.
- Rejects stale latest candles according to `max_age_hours`.
- Only long/short equity allocations are supported. Futures and options are rejected until verified margin and instrument-specific valuation inputs are integrated.

## Calculations

- Daily simple returns from consecutive stored closes.
- Portfolio return series from signed target notionals divided by supplied capital.
- Equity curve compounded from the portfolio return series.
- Average daily traded value proxy: mean(close × volume).
- Historical stress scenarios:
  - synchronized worst observed portfolio day;
  - per-instrument adverse historical extremes (minimum return for long holdings, maximum for shorts).
- Delegates covariance, drawdown, liquidity, stress and margin controls to the existing portfolio risk gateway. Equity holdings have zero derivatives margin by contract.

## Boundaries and limitations

- The endpoint is diagnostic research only; it does not generate orders, rebalance or execute.
- Exchange-qualified storage keys do not authenticate upstream candle provenance. The caller/operator must verify the ingestion source and data quality.
- Average traded value is not order-book depth, executable liquidity or market impact.
- Historical stress scenarios are not forecasts and cannot represent unobserved events.
- The endpoint does not yet run a full multi-symbol strategy walk-forward; it validates a supplied research allocation against aligned stored daily history.
- Paper trading remains enabled; live execution and execution permission remain disabled.
