# Phase 2: Futures Intelligence Refinement

## Historical validation endpoint

`POST /api/futures/history/validate`

The endpoint accepts 2–500 chronological snapshots. Each snapshot contains one normalized spot observation and one or more normalized futures contract observations. The caller must supply verified provenance and exchange-master-derived expiry and lot size.

Optional controls:
- `max_snapshot_gap_seconds`: maximum gap between spot observations (default 86,400; maximum 604,800).
- `max_timestamp_skew_seconds`: maximum spot/futures observation skew (default 60).
- `min_abs_change_pct`: noise threshold for price/OI buildup classification (default 0.05).
- `expiry_basis_threshold_pct`: descriptive basis-convergence threshold (default 0.10).

## Metrics

- Spot/futures basis and annualized basis by contract and observation.
- Price and OI percentage changes computed from consecutive observations of the exact same instrument key and expiry. Provider-supplied daily change fields are not used by this historical evaluator.
- Long buildup, short buildup, short covering, long unwinding, unchanged or unclassified.
- Near/far OI migration proxy calculated in underlying units, accounting for each snapshot's verified lot size.
- Expiry-session basis observations, only when the timestamp is on the contract expiry date and no later than 15:30 Asia/Kolkata.

## Integrity requirements

- One underlying and one provider/source lineage across the supplied history.
- Verified observations only; historical, live and delayed provenance statuses are accepted.
- Spot/futures timestamps must remain within the configured skew.
- Snapshot timestamps must be strictly increasing and gaps bounded.
- Duplicate instruments and duplicate expiries inside a snapshot are rejected.
- Missing prior contract observations remain unclassified; no synthetic changes or backfilled prices.

## Interpretation limits

- Open interest is outstanding positions, not participant-level flow. A near-expiry OI reduction matched with far-expiry OI growth is only a rollover proxy, not proof of actual rollover.
- Expiry-session spot/futures basis is an observed convergence proxy, not official NSE settlement price or final traded price.
- No historical futures feed, Kite CLI futures adapter, fill model, costs, slippage, margin or P&L simulation is added here. The API validates supplied normalized data; it does not fetch it.
- Results are research diagnostics, not trade instructions.

Paper trading remains enabled. Live execution and order placement remain disabled.
