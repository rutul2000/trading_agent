# Walk-forward strategy portfolio research

## Endpoint

`POST /api/quantitative/stored/multi-symbol-portfolio-lifecycle`

This endpoint runs registered strategy variants across exact-aligned stored NSE daily candles, applies the chronological per-trial research lifecycle, and evaluates a separate research portfolio of the resulting symbol/strategy return sleeves.

## Portfolio methodology

- Each registered symbol/strategy trial is a distinct return sleeve, mapped back to its underlying NSE symbol using the runner's per-symbol trial provenance.
- An initial training window is followed by sequential, non-overlapping OOS test folds.
- At each fold boundary, estimate each sleeve's mean and sample volatility from all prior observations only.
- Exclude non-positive-mean and zero-volatility sleeves; rank eligible sleeves by training mean divided by volatility.
- Apply an absolute pairwise correlation guard calculated from the same training prefix.
- Enforce gross exposure, per-sleeve exposure, maximum sleeve count, and aggregate underlying-symbol exposure caps. Multiple strategy sleeves on one NSE symbol share the same symbol cap.
- Fit final holdout weights once using the full development period; apply them unchanged to the isolated final holdout.

## Portfolio turnover friction

- Calculate rebalance turnover as the sum of absolute sleeve-weight changes between the prior and next portfolio, including initial deployment from cash.
- Deduct the configured `rebalance_cost_bps` from the first OOS observation of each fold and the final holdout.
- The default is 10 bps per 100% of traded portfolio weight; the API accepts 0–500 bps.
- This is an explicit portfolio-transition friction assumption, not a date-effective statutory NSE cost schedule. It is separate from the underlying runner's simplified per-strategy fee/slippage assumptions.
- Gross and net portfolio return series and the turnover/cost for each fold are both reported.

## Interpretation and limitations

This is a transparent training-window selection heuristic, not an optimizer or a deployment selector. The sleeves are strategy-return sleeves, not direct stock holdings. The underlying-symbol cap constrains combined sleeve weights for the same NSE symbol but does not model direct holdings, sector concentration, order-book liquidity, market impact, or derivatives exposure. The fold schedule is a research diagnostic, not a live rebalance schedule.

The per-trial lifecycle continues to report independent walk-forward and holdout diagnostics, PBO only under complete trial-universe conditions, and deferred DSR. Source returns are not modified. Results do not establish profitability or authorize execution.

Paper trading remains enabled; live execution and execution permission remain disabled.
