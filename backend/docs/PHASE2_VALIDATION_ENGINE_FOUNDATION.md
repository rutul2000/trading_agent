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


## NSE date-effective cost registry and event-driven fill simulation

The registry supports four NSE product classifications only: equity delivery,
equity intraday, equity futures and equity options. It returns a versioned
schedule effective from **2026-04-01**, the latest effective date among the
included statutory inputs. The exchange transaction rates are effective from
2026-03-01; STT rates are effective from 2026-04-01; stamp duty is based on the
central securities stamp-duty schedule effective from 2020-07-01; SEBI turnover
fees are Rs 10 per crore; GST on SEBI fees is 18%. Source URLs and effective-date
provenance are returned with each schedule. Dates before 2026-04-01 and
unsupported products are rejected rather than extrapolated.

Brokerage and DP charges are not statutory and default to zero; callers must
supply broker/account-specific values. Options exercise STT on intrinsic value
is not part of the premium-trading round-trip estimate. The registry is NSE
only and is not a broker contract-note calculator.

### Event-driven fills

`POST /api/strategy-engines/validation/event-driven-fills` accepts ordered,
timezone-aware OHLCV bars and market or stop-market order events. An order can
only begin filling on a bar strictly after its submission timestamp. Market
orders reference the next eligible bar open. Stop-market orders trigger on the
bar high/low and use the worse of the bar open and stop price to model gaps.
Adverse slippage is applied after the reference price.

A shared per-bar volume budget limits aggregate fills to the configured
participation rate (capped at 25%). Partial fills may remain pending for a
bounded number of bars; residual quantity expires. This is a conservative
bar-based approximation, not proof of queue execution. No limit orders,
bid/ask reconstruction, market-impact calibration, latency, margin or broker
integration is included.

New read-only endpoints:
- `POST /api/strategy-engines/validation/nse-cost-schedule`
- `POST /api/strategy-engines/validation/event-driven-fills`

Paper trading remains enabled; live execution remains disabled.


## Out-of-sample fold reporting and portfolio risk

New read-only endpoints:

- `POST /api/strategy-engines/validation/out-of-sample`
- `POST /api/strategy-engines/validation/portfolio-risk`

The out-of-sample reporter accepts realized net-return observations grouped by
chronological test fold. It rejects duplicate/non-increasing timestamps,
overlapping folds, out-of-order folds and a holdout that does not begin strictly
after the final fold. It reports each fold independently and a pooled result
formed only by concatenating non-overlapping test periods. An optional holdout
is reported separately and is never included in the fold aggregate. Trade
returns may be supplied separately for win rate, profit factor and expectancy;
period returns drive compounded performance, drawdown, annualized volatility,
Sharpe and Sortino.

The reporter does not fit a model or tune parameters. The caller remains
responsible for fitting and feature/label construction strictly within each
training fold, ensuring that test-fold returns are net of the intended cost and
fill assumptions, and keeping the holdout untouched until final evaluation.
The endpoint cannot independently prove that upstream data was not leaked or
that a purported holdout was never inspected. Annualization assumes equally
spaced observations and an explicit caller-supplied periods-per-year value.

Portfolio risk accepts chronological portfolio snapshots with equity, gross
and net exposure, turnover and symbol-level position market values. It reports
equity-curve returns, compounded and annualized performance, drawdown, gross
and net exposure as a percentage of equity, maximum single-position weight,
position HHI/effective count, and cumulative turnover relative to average
equity. Market values, exposure and turnover must use consistent currency
units. Position weights may exceed 100% when leverage is present.

This increment is descriptive analytics only. It does not reconcile broker
holdings, infer missing valuations, estimate covariance, VaR or expected
shortfall, or run stress tests. No portfolio optimizer, parameter selection,
broker calls or order placement is introduced. Paper trading remains enabled;
live execution remains disabled.
