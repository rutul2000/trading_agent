# Phase 2 Validation Engine — Walk-forward and cost foundation

## Scope

This increment establishes deterministic chronological walk-forward windows and a configurable Indian-market round-trip cost estimator. It is a research utility only: no broker access, order placement, strategy fitting, synthetic candles, or historical-data mutation.

## Walk-forward policy

- Inputs are timestamped observations in strictly increasing order; duplicates, naive timestamps and out-of-order rows are rejected.
- Expanding windows retain all prior training observations. Rolling windows retain exactly the configured training length.
- A configurable gap is excluded between each training window and its test window. The gap is measured in observations, not calendar days.
- Test windows advance by the configured step. The returned indices are half-open intervals, so callers can slice the original data without copying or ambiguity.
- This utility does not itself fit models, tune parameters, or claim that a strategy passed out-of-sample validation. Any feature engineering, labels, or model fitting must be performed inside each training fold only.

## Indian-market cost model

The estimator accepts an explicit cost schedule with decimal-fraction rates and fixed charges. It models brokerage on both orders (with a per-order cap), STT on sell turnover, stamp duty on buy turnover, exchange transaction charges, SEBI turnover charges, GST on brokerage/exchange/SEBI, caller-supplied slippage on both legs, and optional fixed sell-side DP charges.

**No statutory rates are hardcoded.** The caller must supply product/segment-specific rates, effective date, schedule name and source reference verified against current official exchange, regulator and broker documents. Rates differ by product, delivery/intraday and time. This estimator is not a contract note or tax/legal determination.

## Next validation increments

1. Add a verified, date-effective NSE charge schedule registry with source provenance and product classification.
2. Build event-driven, next-bar/next-quote execution assumptions from stored observations; model gaps, stops, partial fills and liquidity conservatively.
3. Add fold-level strategy evaluation and untouched holdout reporting. Parameter selection must remain inside training folds.
4. Add portfolio-level exposure, concentration, turnover, drawdown and risk-adjusted metrics.
5. Report net expectancy, profit factor, max drawdown, Sharpe/Sortino, turnover, exposure and out-of-sample degradation; do not optimize accuracy alone.

Paper trading remains enabled. Live execution remains disabled.
