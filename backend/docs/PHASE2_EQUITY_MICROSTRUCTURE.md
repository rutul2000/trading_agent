# Phase 2 — Advanced Equity Microstructure Intelligence

## Scope

This increment adds deterministic, read-only diagnostics over caller-supplied,
already-completed OHLCV candles. It does not fetch data, resample timeframes,
modify stored candles, or place orders.

Endpoint: `POST /api/strategy-engines/equity/microstructure`.

## Implemented diagnostics

- Opening Range Breakout (ORB): configurable exchange session open, close,
  timeframe, and opening-range duration. The ORB is unavailable until every
  opening-range candle is present and complete. Breakout state is based on the
  latest completed close, not an intrabar tick.
- Session VWAP: typical-price × volume accumulation. It is emitted only when
  the supplied current-session series begins at the configured session open.
  The caller must supply a continuous session series; gaps are rejected.
- Previous-session high/low: only used when the caller explicitly asserts
  completeness. The engine then verifies contiguous bars from configured
  session open through session close at the declared timeframe.
- Failed breakout: a transparent two-close rule. A close beyond the prior
  lookback high/low followed by the next close back through that level marks a
  failed upside/downside breakout. This is a heuristic, not proof of an
  institutional liquidity trap.
- Volume profile: an explicitly approximate histogram assigning each candle's
  volume to the bin containing its typical price. It is not true exchange
  volume-at-price and must not be described as such.
- ATR-based risk references: only emitted when enough history exists. These
  are research references, not broker orders or guaranteed execution levels.

## Data and time assumptions

- Candle timestamps are bar-open timestamps. Epoch seconds, epoch milliseconds,
  and timezone-aware ISO-8601 values are accepted; naive timestamps are rejected.
- Timezone and session boundaries default to Asia/Kolkata and 09:15–15:30, but
  can be configured. The engine does not infer holidays, special sessions,
  symbol-specific sessions, or exchange calendar changes.
- All supplied candles are assumed complete. The caller must exclude an
  in-progress candle.
- Current-session candles must be strictly chronological, unique, contiguous,
  and within the configured session.
- Previous-session candles may be partial for diagnostics, but their high/low
  are never used unless `previous_session_complete=true` and the full session
  is validated.
- VWAP is unavailable if the supplied series starts after the configured
  session open or has zero cumulative volume.

## Signal semantics

The directional score is a heuristic combination of ORB, VWAP, previous-session
levels, and failed-breakout evidence. BUY/SELL requires a score threshold and
minimum feature coverage; otherwise HOLD. The confidence field is heuristic
signal strength multiplied by feature coverage, **not a calibrated probability
of profit**.

The endpoint always reports `paper_trading=true`,
`live_execution_enabled=false`, and `orders_placed=false`. It is isolated
from broker write APIs.

## Follow-up integration

This is a normalized-input analytics endpoint. It does not claim the current
Kite CLI provides all session candles, complete previous-session history, or
exchange volume-at-price. A future adapter should only be added after each
source field, timestamp, session completeness, and freshness can be verified.
