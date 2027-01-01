# Managed multi-symbol Kite CLI ingestion

## Behaviour
- The dashboard keeps its selected-symbol WebSocket for chart updates.
- The ingestion controller starts one read-only Kite CLI tick stream for each other watchlist symbol (up to 20).
- Changing the watchlist or selected chart symbol reconciles the background stream set.
- Each stream sends normalized ticks through the existing `data_manager._handle_tick` path. The existing candle validator and persistence code remain the single write path for live candles.
- Stream state is exposed at `GET /api/kite-cli/ingestion/status`.

## Endpoints
- `POST /api/kite-cli/ingestion/start` with `{"symbols":["NSE:INFY","NSE:TCS"]}`
- `GET /api/kite-cli/ingestion/status`
- `POST /api/kite-cli/ingestion/stop` (optional body with symbols; omitted body requests all streams stop)

Only exchange-qualified NSE/BSE equity symbols are accepted. The endpoint rejects more than 20 symbols. It does not expose arbitrary CLI commands.

## Important limitations
- This starts live candle collection from the first received tick; it does not backfill missing historical candles. Use the existing historical endpoint for historical coverage.
- A stream that exits unexpectedly is marked as an error. Automatic reconnect/backoff is intentionally not enabled; do not interpret an error state as fresh data.
- Sending an empty symbol list to the start endpoint reconciles the managed set to zero streams. The stop endpoint can also stop all streams when called without a body.
- Application shutdown requests termination of all managed CLI processes and waits briefly for worker threads to finish.
- Kite CLI process concurrency and provider/account limits must be verified in the user's authenticated environment before increasing the watchlist beyond a small set.
- The selected chart already owns a separate WebSocket stream, so the dashboard excludes the selected symbol from background ingestion to avoid duplicate processes.
- Per-symbol status currently reports stream start, last tick and tick count. Candle freshness should still be checked through the stored-data quality endpoint.
- Automated tests cover JSONL tick validation, symbol limits, empty-list stop behaviour and duplicate-start prevention.

## Safety
All commands are fixed read-only market-data stream commands. No order placement, GTT, portfolio mutation or live execution is implemented. Paper trading remains enabled and live execution remains disabled. No historical rows are modified or repaired.
