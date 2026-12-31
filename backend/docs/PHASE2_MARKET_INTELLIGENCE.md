# Phase 2 Market Intelligence

## Scope
This phase adds deterministic, read-only diagnostics over caller-supplied normalized observations. It does not claim a live index, sector, breadth or India VIX adapter is connected, and it does not fabricate missing market data.

## API
`POST /api/market-intelligence/analyze`

The request accepts:
- One or two index snapshots; NIFTY is required and BANKNIFTY is optional.
- One or more breadth snapshots, each labelled with its exact universe (for example NIFTY50 or NIFTY500).
- One India VIX snapshot.
- Optional sector snapshots with 1-day and 5-day returns.
- Provenance for every observation: provider, source, instrument key, exchange, observed/received timestamps, live/delayed/historical/unknown status and verification flag.

Only verified, fresh live/delayed observations within the configured timestamp-skew window contribute. Missing, stale or unverified fields remain unavailable; they are never silently replaced with zero. Sector relative strength is computed against NIFTY for the same return horizon.

## Diagnostics
- NIFTY 1-day, 5-day and 20-day momentum.
- Optional BANKNIFTY 5-day confirmation.
- Average advancing percentage across usable breadth universes.
- India VIX heuristic risk band and change context.
- Sector relative strength and leading/inline/lagging labels.
- Weighted heuristic market-regime score, component coverage and bullish/neutral/bearish label.

## Important limitations
- The score is a transparent heuristic, not a calibrated probability, forecast, or trade instruction.
- VIX bands and sector leadership thresholds are configurable in code and are not exchange-defined classifications.
- The endpoint does not fetch data. A future adapter must verify Kite CLI support and exact fields before claiming live coverage.
- Breadth counts must be calculated from a clearly defined, point-in-time universe; callers must avoid survivorship and constituent look-ahead bias.
- Sector/index returns must use consistent timestamps and return horizons.
- No order placement or live execution is implemented. Responses explicitly report paper trading enabled and live execution disabled.
