# Phase 2: Historical Options Strategy Validation

## Endpoint

`GET /api/kite-cli/options/strategy/historical-validation`

Parameters:
- `underlying` (required)
- `expiry` (optional, YYYY-MM-DD)
- `max_entry_snapshots` (1–5000, default 500)
- `min_samples` (1–10000, default 5)

## What it evaluates

The evaluator uses only stored, verified `live` or `delayed` option-chain snapshots. Each eligible snapshot/contract pair is treated as an entry observation. It reports:
- Gross per-unit expiry intrinsic outcome and return from the observed entry LTP.
- Premium markout to the last later observed LTP before the expiry cutoff.
- Entry-time Black–Scholes–Merton IV and theta, plus observed IV change where valid bid/ask midpoint quotes permit an IV solve.
- Aggregate and CE/PE metrics.

## Important interpretation limits

- An LTP is an observation, not a guaranteed executable fill.
- Expiry intrinsic is computed from the last verified expiry-session spot snapshot received no later than 15:30 IST. This is an observed spot proxy, **not** the official exchange settlement price.
- If no verified expiry-session spot observation exists, that expiry is not scored. The evaluator never substitutes a prior-day spot or invents an outcome.
- Theta is the entry-time BSM per-calendar-day sensitivity. A linear run-rate is shown only as a sensitivity, not realized theta attribution.
- IV is model-derived from valid bid/ask midpoints using a 6% continuously compounded risk-free-rate assumption and 0% dividend yield.
- Brokerage, taxes, spread impact, slippage, lot sizing and fills are excluded. Results are gross per underlying unit.
- Multiple snapshots of the same contract are overlapping observations, not independent trades. Use chronological grouped walk-forward testing before drawing conclusions about strategy performance.

Paper trading remains enabled. Live execution and order placement remain disabled.
