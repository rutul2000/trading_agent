# Multi-symbol market-data health

## Endpoint

`GET /api/kite-cli/ingestion/health`

Example:

```text
/api/kite-cli/ingestion/health?symbols=RELIANCE,INFY,TCS,HDFCBANK,ICICIBANK,SBIN&timeframe=5minute&limit=500&max_age_hours=1
```

The endpoint combines:
- Managed Kite CLI stream state, when a symbol has a background stream.
- Locally persisted candle count and requested-history coverage.
- Latest stored candle age and configured freshness threshold.
- Invalid OHLCV rows, duplicate and out-of-order timestamps, and detected intraday gaps.
- A per-symbol `research_ready` flag and aggregate health counts.

Up to 20 comma-separated equity symbols are accepted. Unqualified symbols resolve to NSE storage first, with a legacy unqualified-symbol fallback. Exchange-qualified NSE/BSE symbols retain their exchange identity.

## Status semantics

- `healthy`: at least 60 candles, not stale, no integrity errors or detected intraday gaps, and no managed-stream error.
- `insufficient_history`: fewer than 60 stored candles.
- `stale`: latest stored candle exceeds the requested age threshold.
- `invalid_data`: invalid OHLCV, duplicate timestamps, or out-of-order rows.
- `gaps_detected`: potential missing intraday candles within the same regular-session date.
- `stream_error`: the managed CLI stream ended unexpectedly.
- `no_history`: no stored candles were found.

A candle-quality status of `incomplete` can mean only that fewer rows exist than the requested `limit`; it does not automatically block research when at least 60 valid, fresh candles are available. The response preserves both requested-history coverage and the independent readiness decision.

A symbol reported as `not_managed` may still be streamed by the dashboard's selected-chart WebSocket. Absence from the managed stream list is therefore not treated as a stream failure.

## Limitations and safety

- Freshness is assessed against the caller-supplied age threshold; this endpoint does not apply an exchange holiday or market-session calendar.
- Gap detection is a diagnostic heuristic and may flag legitimate feed/session irregularities for review.
- The endpoint is read-only. It does not backfill, repair, delete, resample, interpolate or synthesize candles.
- It does not trigger strategy execution or broker orders.
- Paper trading remains enabled; live execution remains disabled.
