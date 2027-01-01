# Candle ingestion integrity safeguards

## Scope

This change adds validation at the candle write boundaries without changing
existing stored history:

- The legacy `POST /api/candles` endpoint validates timestamp, finite positive
  OHLC prices, non-negative volume, and the OHLC range before writing. Invalid
  payloads return HTTP 422.
- Broker ticks are checked before updating the quote cache or invoking the
  downstream tick callback. Non-finite/non-positive prices and negative volume
  are rejected.
- Live aggregation validates the latest persisted candle before using it as
  aggregation state. A malformed historical row is logged and left untouched.
  Aggregation will not overwrite that row in its existing timeframe bucket;
  a later bucket may start from the next valid tick.
- Generated demo advancement refuses to use an invalid stored baseline.

Historical broker ingestion continues to use the existing batch validator and
deduplication behavior.

## Non-destructive policy

No historical candle is repaired, interpolated, deleted, or rewritten by this
change. The validation helper is read-only. A rejected candle is logged with
symbol/timeframe context where available.

## Test coverage

The candle-quality tests cover valid candles at different equity price scales
(INFY, TCS, HDFCBANK) and malformed examples including the previously observed
RELIANCE-style low-above-open anomaly, a high-below-open anomaly, NaN price,
and negative volume.

## Operational follow-up

Use the stored-data validation endpoint to identify existing bad rows. Existing
invalid rows require separate, explicitly reviewed remediation; this safeguard
only prevents new invalid data from entering through the covered paths.
