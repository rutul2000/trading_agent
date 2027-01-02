# Walk-forward strategy portfolio research

## Endpoint

`POST /api/quantitative/stored/multi-symbol-portfolio-lifecycle`

This endpoint runs registered strategy variants across exact-aligned stored NSE daily candles, applies the chronological per-trial research lifecycle, and evaluates a separate research portfolio of the resulting symbol/strategy return sleeves.

## Portfolio methodology

- Each registered symbol/strategy trial is a distinct return sleeve.
- An initial training window is followed by sequential, non-overlapping OOS test folds.
- At each fold boundary, estimate each sleeve's mean and sample volatility from all prior observations only.
- Exclude non-positive-mean and zero-volatility sleeves; rank eligible sleeves by training mean divided by volatility.
- Apply an absolute pairwise correlation guard calculated from the same training prefix.
- Allocate equal capped weights, bounded by gross exposure, per-sleeve exposure and maximum sleeve count. Weights remain fixed within each test fold.
- Fit final holdout weights once using the full development period; apply them unchanged to the isolated final holdout.

## Interpretation

This is a transparent training-window selection heuristic, not an optimizer or a deployment selector. The sleeves are symbol/strategy trial returns, not direct stock holdings. Fold reweighting turnover costs are not simulated; underlying strategy returns retain the runner's simplified fee/slippage assumptions. It does not authenticate source candles, establish profitability, or authorize execution.

The per-trial lifecycle continues to report independent walk-forward and holdout diagnostics, PBO only under complete trial-universe conditions, and deferred DSR. This portfolio layer adds a separate cross-trial OOS portfolio diagnostic and never mutates source returns.

Paper trading remains enabled; live execution and execution permission remain disabled.
