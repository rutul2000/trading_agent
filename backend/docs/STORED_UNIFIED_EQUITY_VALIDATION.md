# Stored Unified Equity Data Validation

## Endpoint

`GET /api/strategy-engines/equity/unified/stored`

Query parameters:
- `symbol`: required equity symbol, for example `RELIANCE`.
- `timeframe`: stored base timeframe (default `5minute`).
- `limit`: maximum stored candles to inspect (60–2000, default 1000).
- `max_age_seconds`: maximum age for the latest closed base-timeframe candle (default 900).

## Assembly

The endpoint reads the local `candles` table and composes the existing feature, microstructure, and independent-timeframe engines. It does not fetch broker data, place orders, resample candles, or create synthetic bars.

- NSE-qualified storage symbols are preferred when present; explicit exchange-qualified symbols are preserved.
- Only bars whose nominal close time is not later than the request time are eligible.
- Multi-timeframe analysis uses independently persisted 5-minute, 15-minute, 60-minute, and daily series. Missing series remain unavailable; they are not resampled from the base timeframe.
- Session microstructure is calculated only from the latest stored exchange-local session. Previous-session levels are enabled only when the stored previous session covers the full configured session contiguously.
- Generic cumulative-series VWAP is excluded from the unified technical score; session VWAP comes only from the session-aware microstructure analyzer.
- Invalid stored OHLCV blocks directional recommendations. Stale base candles also force HOLD.
- Market context is explicitly reported as not supplied; the endpoint does not infer NIFTY, breadth, VIX, or sector observations from stock candles.

## Data-quality interpretation

The response includes storage symbol, closed candle count, latest closed candle time and age, invalid/duplicate counts, estimated intraday gaps, warnings, and a zero synthetic-candle count. A requested history limit larger than the available history is reported as incomplete coverage, not repaired.

The existing unified score remains heuristic. Its confidence is not a calibrated probability or probability of profit. All output remains research-only with paper trading enabled, live execution disabled, and no orders placed.

## Known boundaries

- The endpoint uses the timestamp convention already stored in the candle table (bar-open epoch seconds) and timeframe nominal durations to exclude unfinished bars. Provider-specific shortened final bars and exchange special sessions require explicit calendar/session metadata before they can be treated as complete.
- A missing or incomplete current session can make microstructure unavailable; this does not cause missing evidence to become a neutral vote.
- Market regime and sector context must be supplied by a separately verified market-observation pipeline in a later integration step.
