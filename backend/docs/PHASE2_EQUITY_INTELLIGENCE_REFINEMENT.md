# Phase 2: Equity Intelligence Refinement

## Scope

This increment strengthens the existing read-only equity intelligence path. It does not add broker data fetching, resampling, order placement, or live execution.

### Multi-timeframe confirmation

- The unified equity assessment may use independently calculated timeframe alignment only when at least two valid directional timeframe analyses support a side.
- When an alignment object is supplied but it is conflicting, insufficient, unavailable, or not confirmed, the unified directional action is forced to HOLD.
- Missing MTF input remains distinguishable from a supplied-but-unconfirmed MTF result.

### Opening Range Breakout

- The opening range is calculated only from the complete configured opening-range bars.
- Directional ORB scoring requires a configurable number of consecutive post-range candle closes beyond the opening-range boundary (default: two; allowed: one to five).
- A break without the required consecutive closes is marked pending and receives no directional ORB score.
- Candle timestamps are bar-open timestamps; callers remain responsible for supplying completed candles only.

### Volume profile

- OHLCV candles do not provide true exchange volume-at-price.
- The proxy now distributes each candle's volume uniformly over the price bins intersecting that candle's high-low range.
- Per-bin allocations are exposed and sum to the supplied session volume, subject to rounding.
- The output remains explicitly labelled as an approximation; it must not be represented as exchange-level volume profile or order-book liquidity.

### Failed breakouts and risk

- Existing failed-breakout detection remains based on a completed breakout close followed by a completed close back through the reference boundary.
- No synthetic bars, missing-data backfills, or forward-looking observations are introduced.
- Directional risk references remain ATR-based and heuristic, not calibrated probabilities or guaranteed trade outcomes.

## Validation

Tests cover consecutive-close ORB confirmation, pending breakouts, range-based volume allocation, MTF confirmation gates, existing failed-breakout rules, session boundaries, candle integrity, and read-only route behavior.

Paper trading remains enabled. Live execution and order placement remain disabled.
