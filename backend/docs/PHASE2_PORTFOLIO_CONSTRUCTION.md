# Research-only portfolio construction

## Purpose

The portfolio construction layer converts caller-supplied research candidates into deterministic target capital weights under explicit gross, net, per-position, sector and pairwise-correlation limits. It is not an execution service.

## Candidate schema

Each candidate requires:
- `symbol`: unique instrument identifier
- `side`: `LONG` or `SHORT`
- `sector`: non-empty sector classification
- `expected_return_pct`: non-negative expected return magnitude per a common horizon
- `volatility_pct`: strictly positive volatility estimate for the same horizon
- `confidence`: caller-supplied value from 0 to 1

The heuristic ranks candidates by expected return × confidence / volatility². It allocates greedily in descending score order while enforcing the configured limits. Ties are resolved by symbol for deterministic results.

## Correlation guard

An optional symmetric correlation matrix can be supplied. A candidate is rejected if its absolute correlation with any already allocated candidate is greater than or equal to the configured threshold. Missing pairwise correlations are left unknown and do not trigger a rejection. This is deliberately a conservative but simple guard, not a substitute for covariance-aware portfolio risk.

## Safety and limitations

- Outputs are target notionals only; they do not include share quantities or order instructions.
- No broker, Kite CLI, market-data or database access is performed.
- No order placement, automatic strategy selection, portfolio rebalancing or capital deployment occurs.
- Inputs are caller-supplied and unauthenticated.
- The method does not estimate portfolio volatility, tail risk, liquidity, impact, derivatives margin or stop-loss risk.
- A portfolio-level risk gateway must add loss limits, instrument-specific sizing, liquidity and margin checks before any future execution architecture.
- Paper trading remains enabled; live execution remains disabled; `execution_allowed` is always false.
