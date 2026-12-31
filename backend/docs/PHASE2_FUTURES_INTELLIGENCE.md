# Phase 2 Futures Intelligence
## Scope
Deterministic read-only analytics over normalized `FuturesContractObservation` and `MarketIndexObservation` inputs. The route does not claim a provider feed is connected or fetch futures data itself.
## Diagnostics
- Expiry ordering and duplicate-expiry rejection.
- Verified live/delayed freshness checks and bounded spot/futures timestamp skew.
- Spot-futures absolute and percentage basis; annualized basis using calendar days to expiry, omitted on/past expiry day.
- Near/far calendar spread and price/OI buildup classification when comparable changes exist.
- Far-expiry share of OI across the two nearest usable expiries, labelled a distribution proxy, not confirmed rollover flow.
- OI underlying units = OI contracts multiplied by verified lot size.
## API
`POST /api/futures/analyze` accepts one normalized spot and one to thirty normalized futures observations. Provenance is mandatory. Stale/unverified observations are excluded from calculations.
## Limitations
Caller must resolve contracts against a current verified exchange/broker instrument master and provide correct lot sizes and expiries. No Kite CLI futures adapter is included until the CLI's supported futures instruments and quote payload are verified. OI share is not transaction-level rollover volume. No order placement or live execution is implemented.
