# Phase 2: Advanced Trading Intelligence & Validation

## Objective

Extend the PR #22 research foundation into six integrated, independently testable capabilities. All engines consume normalized, timestamped market data and publish evidence, quality, freshness and provenance. No engine may infer that missing provider data exists.

## Non-negotiable safety and data rules

- Paper trading remains enabled; live execution remains disabled.
- Kite CLI access remains read-only. Do not expose order-placement, GTT, or arbitrary CLI execution.
- Every provider snapshot records provider, instrument identity, exchange, source timestamp, received timestamp, freshness status and validation warnings.
- Distinguish provider-observed values from derived values. Derived Greeks/IV must record their model, inputs and assumptions.
- Missing, stale, delayed, partial or unverified data blocks dependent contract-level conclusions; it must never be silently replaced with fabricated values.
- Never synthesize or rewrite historical candles.
- Research outputs are not performance guarantees or order instructions.

## Workstreams and acceptance criteria

### 1. Options intelligence
- Provider capability discovery and a verified option-chain adapter.
- Contract identity validation: underlying, expiry, strike, CE/PE, lot size and instrument token/symbol.
- Chain quality: timestamp/freshness, bid/ask validity, volume/OI, missing strikes and duplicate contracts.
- Greeks and IV with explicit pricing model, rate, time-to-expiry convention and input provenance.
- PCR, OI changes, max pain, ATM IV, skew and term structure, expiry proximity and liquidity diagnostics.
- Do not classify buildup from OI change alone; require comparable option-price change.
- No contract ranking when chain provenance or required inputs are invalid.
- Append-only local option-chain snapshot persistence, with exact-contract comparisons against the prior verified snapshot.
- OI and option-price percentage changes are calculated only for matching instrument key, underlying, expiry, provider and source, within a configurable maximum time gap. First snapshots remain baselines.
- Contract price/OI classifications are diagnostics for the option contract itself; they must not be presented as proof of directional positioning in the underlying.
- Snapshot collection is explicit via `POST /api/kite-cli/options/snapshots/collect`; latest persisted diagnostics are available via `GET /api/kite-cli/options/snapshots/latest`.

### Options model-derived IV and Greeks

- `GET /api/kite-cli/options/analytics/latest` enriches the latest persisted chain with independently calculated bid-, ask-, midpoint- and LTP-derived IV and Greeks.
- European Black-Scholes-Merton with explicit continuously compounded annual risk-free rate and dividend-yield assumptions (defaults 6% and 0%, configurable on the endpoint).
- ACT/365 time to 15:30 Asia/Kolkata on the supplied expiry date. No exchange-holiday adjustment; the expiry date must be verified.
- Bounded bisection IV solver; invalid, expired, intrinsic-bound and out-of-bracket prices return unavailable reasons.
- Greeks are per underlying unit: Delta, Gamma, Theta per calendar day, Vega per one volatility percentage point and Rho per one rate percentage point.
- Quote sources remain separate; midpoint requires both bid and ask. LTP outside the spread is flagged. All IV/Greeks are model-derived, not provider-supplied.

### 2. Futures intelligence
- Verified futures contract master and expiry/lot-size identity.
- Price/OI buildup classification requires both price and OI changes from comparable snapshots.
- Spot-futures basis, annualized basis where valid, expiry proximity, calendar spreads and rollover history.
- Reject mismatched underlyings/expiries and stale or incomplete snapshots.

### 3. Market intelligence
- Independently sourced NIFTY and BANKNIFTY observations.
- Sector constituents/weights and sector relative strength/rotation.
- Advance/decline, breadth participation and percentage above selected moving averages.
- India VIX with source timestamp and provenance.
- FII/DII only if a verified source and publication timestamp are available; label delayed/publication-based data accurately.

### 4. Equity intelligence
- Independent, freshness-checked timeframe histories; never infer higher timeframes by resampling incomplete data.
- Session-aware opening-range breakout with configurable opening window and exchange calendar.
- Volume profile/value area/POC with documented binning and session scope.
- Failed-breakout/retest detection with explicit confirmation rules.
- Each signal returns evidence, invalidation conditions and data-quality status.

### 5. Validation and portfolio risk
- Leakage-safe chronological walk-forward and untouched out-of-sample evaluation.
- Train/validation/test boundaries and parameter selection recorded per run.
- Realistic configurable Indian-market cost model: brokerage, exchange/clearing charges, STT, GST, stamp duty, SEBI charges, slippage and applicable contract-specific costs. Rates must be date-effective and source-documented.
- Conservative execution assumptions; document limits of OHLCV fill simulation.
- Bar-level and trade-level metrics, drawdown, exposure, turnover, expectancy, profit factor, Sharpe/Sortino and regime breakdowns.
- Portfolio-level capital, concentration, correlated exposure, position sizing and risk limits; research/paper only.

### 6. ML research
- Start only after feature provenance and leakage checks are in place.
- Regime classification benchmarks against the existing interpretable rules baseline; optional clustering/HMM experiments.
- Chronological walk-forward training and an untouched final holdout.
- Feature importance with stability checks; SHAP is explanatory, not causal.
- Probability calibration (Brier score, log loss, reliability diagnostics) and comparison with uncalibrated baselines.
- Persist model version, feature schema, training window, evaluation window and calibration metadata.
- ML outputs remain research-only until they beat transparent baselines out of sample.

## Integration contract

All six workstreams integrate through the existing shared recommendation/risk layer. An unavailable engine is marked unavailable, not neutral. Confidence must not be described as a statistical probability unless calibrated and validated. Data coverage and quality must remain visible in API responses and dashboard presentation.

## Delivery sequence

1. Audit current providers, instrument metadata, persistence and existing tests; publish a capability matrix.
2. Implement normalized provider snapshot contracts and validation.
3. Implement verified derivatives adapters and options/futures analysis.
4. Implement market and advanced equity/session analytics.
5. Extend walk-forward, costs and portfolio risk validation.
6. Add ML research only after the feature and validation contracts pass.
7. Integrate dashboard views, run full regression suite, document known limitations and open a reviewable PR.

## Definition of done

Each feature has unit and integration tests, explicit unavailable/stale/error behavior, source/freshness metadata, documentation and regression coverage. No live execution path is introduced. A passing test suite does not imply profitability or statistical significance.
