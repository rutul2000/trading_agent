# Phase 2 ML Research Foundation

## Scope

This increment adds two read-only research diagnostics over caller-supplied outputs from independently evaluated chronological folds:

- Probability calibration for binary predictions.
- Feature-attribution stability across fold-specific models.

It does **not** train models, compute SHAP values, select features, optimize thresholds, fetch market data, mutate historical observations, or place orders. The outputs are diagnostics, not trading recommendations.

## Probability calibration

Endpoint: `POST /api/strategy-engines/research/probability-calibration`

Each fold contains a unique positive fold identifier and a non-empty `predictions` list. Every prediction contains:

- `timestamp`: timezone-aware ISO-8601 timestamp.
- `probability`: predicted probability for the positive class, in [0, 1].
- `outcome`: realized binary label, 0 or 1.

Folds and timestamps must be strictly chronological and non-overlapping. The endpoint reports per-fold and pooled out-of-fold sample counts, class balance, Brier score, log loss, fixed-width reliability bins, expected calibration error (ECE), maximum calibration error (MCE), and confusion-matrix metrics at a caller-supplied fixed threshold.

The threshold is descriptive and is never optimized. The endpoint accepts 2–50 fixed-width bins. Empty bins remain visible with null statistics so sample sparsity is not hidden.

Interpretation:

- Lower Brier score and log loss are better, but both combine calibration and discrimination.
- ECE/MCE summarize the gap between average predicted probability and observed frequency within bins; they depend on binning and sample size.
- Reliability-bin counts must be inspected. Small samples can produce unstable estimates.
- Accuracy, precision, recall and F1 at a fixed threshold are operating-point metrics, not calibration metrics.

Only genuinely out-of-fold predictions should be supplied. All feature engineering, labels, fitting, model selection and any calibration mapping must be learned using training data within each fold. This endpoint cannot independently prove that upstream predictions are leakage-free. A final holdout should remain separate and untouched until the research process is frozen.

## Feature-attribution stability

Endpoint: `POST /api/strategy-engines/research/attribution-stability`

Each fold contains a unique positive fold identifier, timezone-aware `start` and `end` timestamps, and an `attributions` object mapping feature names to signed finite attribution values. Fold windows must be chronological and non-overlapping; every fold must use the same feature universe. At least two features and two folds are required.

The endpoint reports:

- Pairwise Spearman rank correlation of absolute attribution magnitudes.
- Pairwise top-k feature overlap.
- Per-feature mean absolute and signed attribution.
- Mean absolute attribution share.
- Sign consistency across non-zero fold attributions.

Attribution ranks are based on absolute values. Ties are ranked consistently; top-k ties are broken by feature name for deterministic output. Sign consistency is the fraction of non-zero fold attributions matching the majority sign; zero attributions are excluded from that denominator.

For meaningful comparison, use a consistent attribution method, model output, feature scaling and background/reference policy across folds. Each fold's model must be fitted using only that fold's training partition, and attributions must be computed on that fold's held-out observations. Correlated features can redistribute attribution; stability is not causality, importance to future returns, or proof of predictive value. This endpoint does not compute SHAP values or choose features.

## Research and deployment policy

These metrics are intended to support a later regime-aware ML workflow, not to activate one automatically. Do not describe heuristic confidence as probability. Do not deploy or rank a model solely on pooled calibration or feature attribution: combine untouched holdout performance, net-of-cost expectancy, drawdown, regime robustness, sample size and uncertainty.

Paper trading remains enabled; live execution remains disabled. All endpoints are read-only.


## Out-of-fold regime classification

Endpoint: `POST /api/strategy-engines/research/regime-classification`

This read-only diagnostic evaluates caller-supplied predicted regime labels against caller-defined reference labels across chronological, non-overlapping folds. The request supplies an explicit regime universe (for example, `bull_trend`, `bear_trend`, `range`) and folds containing timestamped observations with `actual_regime` and `predicted_regime`.

Reported metrics include per-fold and pooled confusion matrices, accuracy, balanced accuracy, macro F1, per-regime precision/recall/F1 and support, actual/predicted regime distributions, and transition detection precision/recall/F1/agreement. Transition metrics reset at fold boundaries; no artificial transition is counted between separate folds. The explicit regime universe keeps absent classes visible rather than silently dropping them.

The endpoint does not define the ground-truth regime taxonomy, infer labels from returns/VIX/indicators, fit or select a classifier, tune thresholds, or access market data. The reference labeling policy must be specified independently and applied consistently. Any upstream regime labels and model predictions must be generated without using the evaluated fold's future information. This endpoint cannot prove that upstream training or label construction is leakage-free.

Transition detection is descriptive: it does not measure economic costs of delayed detection, regime-specific strategy returns, or whether a regime-conditioned trading policy is profitable. Inspect fold-level metrics and class support; pooled metrics can conceal rare regimes and temporal degradation.


## Regime-conditioned strategy performance and robustness

Endpoint: `POST /api/strategy-engines/research/regime-conditioned-performance`

This read-only endpoint evaluates caller-supplied realized strategy period returns grouped by caller-supplied regime labels across chronological, non-overlapping out-of-sample folds. Each observation contains a timezone-aware `timestamp`, a `regime` from the explicit regime universe, and a finite `return_pct` greater than -100. Each fold has a unique positive identifier and non-empty observations with strictly increasing timestamps.

For each fold and pooled out-of-sample sample, the endpoint reports overall and per-regime sample count, mean and median period return, population volatility, win rate, profit factor, average win/loss, best/worst period, and downside deviation. Per-regime cross-fold robustness includes the fraction of observed folds with positive mean return, mean fold return, dispersion of fold means, and best/worst fold mean. Regimes with no observations remain visible with null metrics.

Returns are assumed to be net of the intended transaction costs, taxes, slippage, sizing and fill assumptions. The endpoint deliberately does not compound or annualize regime-specific returns: observations belonging to one regime can be intermittent and unequally spaced, so treating them as consecutive equal-length periods would misstate performance. Profit factor is null when there are no losing observations. This is descriptive analysis, not a significance test or a profitability guarantee.

Regime labels must be produced independently without future information. This endpoint consumes labels as supplied and cannot verify upstream label provenance, model training, execution assumptions, or cost treatment. Inspect per-fold sample counts and dispersion; pooled averages can hide sparse regimes and unstable results. Paper trading remains enabled; live execution remains disabled.


## Benchmark-relative out-of-sample performance

Endpoint: `POST /api/strategy-engines/research/benchmark-relative-performance`

This read-only endpoint compares caller-supplied paired strategy and benchmark returns across chronological, non-overlapping out-of-sample folds. Every observation must contain one timezone-aware timestamp, `strategy_return_pct`, and `benchmark_return_pct`; both returns refer to exactly the same period boundary. Fold identifiers are unique positive integers.

Per-fold and pooled reports include sample count, arithmetic mean strategy and benchmark returns, mean active return, single-benchmark beta and correlation, annualized arithmetic alpha intercept, annualized tracking error, information ratio, and upside/downside capture. Beta uses sample covariance divided by sample benchmark variance. Alpha is the arithmetic per-period intercept multiplied by the caller-supplied periods per year. Tracking error uses sample standard deviation of active returns with square-root annualization. Capture compares arithmetic mean strategy and benchmark returns within positive- or negative-benchmark periods.

The caller must supply synchronized returns in the same currency and period convention. Strategy returns should be net of intended fees, taxes, slippage, sizing and fill assumptions. Annualization assumes equally spaced observations. Alpha is not risk-free-adjusted Jensen alpha and does not prove skill. Capture ratios may be unstable with small conditional samples. Pooled statistics concatenate paired observations and do not compound across fold boundaries. The endpoint does not fetch benchmark data, infer factor exposures, fit models, test statistical significance, or issue trading recommendations.


## Fold-aware out-of-sample active-return bootstrap

Endpoint: `POST /api/strategy-engines/research/active-return-bootstrap`

This read-only diagnostic estimates a percentile uncertainty interval for the pooled arithmetic mean active period return (strategy return minus synchronized benchmark return). Inputs are caller-supplied paired strategy and benchmark returns, grouped into chronological, non-overlapping out-of-sample folds. Each fold must contain at least the configured block length.

The moving-block bootstrap resamples contiguous paired active-return blocks independently within each fold. It preserves each fold's original sample count, within-block order, and strategy/benchmark pairing. Fold boundaries are never crossed. The response reports the observed pooled mean active return, fold-level means and counts, bootstrap standard error, and the requested percentile confidence interval. A fixed seed makes runs reproducible.

Defaults are 2,000 replications, block length 5 observations, 95% confidence, and seed 7. The API accepts 500–20,000 replications, block lengths of 1–10,000, and confidence levels from 80% to 99%. Choose block length based on the sampling frequency and plausible serial dependence; repeat the analysis across defensible block lengths as a sensitivity check.

This interval is conditional on the supplied folds and the chosen resampling scheme. It is not a hypothesis-test p-value, proof of skill, or forecast of future performance. The method does not correct for multiple strategy trials, parameter searches, data snooping, survivorship bias or upstream leakage. Structural breaks within folds, sparse samples, or inconsistent return intervals can undermine the approximation. Returns must be synchronized; strategy returns should already include intended costs, taxes, slippage and fill assumptions. The statistic is mean active period return, not compounded wealth or a regime-specific metric.


## Probability of backtest overfitting (CSCV)

Endpoint: `POST /api/strategy-engines/research/backtest-overfitting`

This read-only diagnostic estimates the Probability of Backtest Overfitting (PBO) using Combinatorially Symmetric Cross-Validation (CSCV). The caller supplies a single chronological sequence of synchronized period returns for every strategy trial. Each observation contains a timezone-aware timestamp and a `returns` mapping from stable strategy names to net period returns in percent. Every row must contain exactly the same strategy universe; at least two strategies are required.

The observations are divided into an even number of equal-sized contiguous slices (4–16, default 8). For each unique complementary split, half the slices form the in-sample set and the other half form the out-of-sample set. The strategy with the highest in-sample selection metric is selected; its out-of-sample metric is ranked against all supplied strategies. The response reports each split's selected strategy, in-sample metric, out-of-sample metric, mid-rank percentile, logit rank, and the fraction of splits where the selected strategy's out-of-sample rank is strictly below the median (PBO). Complementary duplicate splits are evaluated once. The default selection metric is unannualized Sharpe (sample standard deviation, zero risk-free rate); arithmetic mean return is also supported.

The strategy universe must include all trials that informed the research decision, including materially different parameterizations and discarded variants. PBO is conditional on the supplied universe: omitting trials understates selection pressure. Returns must be synchronized, comparable and net of intended fees, taxes, slippage and fill assumptions. Do not change the strategy universe after inspecting results and then treat the resulting PBO as an unbiased estimate.

CSCV is a model-selection diagnostic, not a replacement for chronological walk-forward testing or a final untouched holdout. Its symmetric combinations can place later slices in the in-sample set; it does not represent a deployable chronological training process. The estimate depends on slice count, chosen metric, trial universe and sample regime. It is not a p-value, probability of future loss, proof of skill or trading recommendation. No models are fitted, parameters searched, market data fetched or source observations modified. Paper trading remains enabled; live execution remains disabled.


## Deflated Sharpe Ratio and trial-universe audit

Endpoint: `POST /api/strategy-engines/research/deflated-sharpe`

The caller supplies the selected strategy's chronological, timezone-aware period returns (`return_pct`), a constant per-period risk-free return, and a trial registry. The registry must contain unique trial IDs, exactly one `selected` trial, and at least one `discarded` or `rejected` trial. Include every strategy and material parameter variant that informed selection, including experiments that were abandoned. The endpoint reports trial status counts so omissions are visible only to the extent the caller supplies a complete registry.

The diagnostic computes the selected return series' unannualized Sharpe, sample-volatility-based standard error adjusted for sample skewness and Pearson kurtosis, an expected maximum null Sharpe benchmark, and the Deflated Sharpe Ratio (DSR). The expected maximum uses the Euler–Mascheroni approximation for the maximum of independent standard-normal trials. The default effective independent trial count equals the registry size (an independence assumption); callers may provide a smaller effective count when justified by dependence among related variants. The effective count must be between 2 and the total registry size.

Returns and the risk-free rate are percentage points per observation and must use the same period convention. The Sharpe is not annualized; observations should be equally spaced. The reported normal-approximation value is conditional on the selected return sample, trial registry, and effective independent trial count. It is not a p-value, probability of future profit, proof of skill, or trading recommendation.

The registry is supplied with each request and is not persisted as a central experiment ledger. A durable, append-only trial registry with parameter fingerprints and provenance remains a separate governance capability; do not imply that this stateless endpoint provides permanent experiment tracking. DSR does not replace PBO/CSCV, chronological walk-forward evaluation, fold-aware uncertainty analysis, or a final untouched holdout. Returns should be net of intended costs, taxes, slippage, sizing and fill assumptions. Paper trading remains enabled; live execution remains disabled.


## Durable experiment and trial registry

The registry provides an append-only audit trail for strategy research:

- `POST /api/strategy-engines/research/experiments` creates an experiment container with an objective and metadata.
- `GET /api/strategy-engines/research/experiments` lists recent experiment containers.
- `GET /api/strategy-engines/research/experiments/{experiment_id}` returns its trial identities.
- `POST /api/strategy-engines/research/experiments/{experiment_id}/trials` registers a strategy trial.
- `GET /api/strategy-engines/research/trials/{trial_id}` returns the immutable definition and full status-event history.
- `POST /api/strategy-engines/research/trials/{trial_id}/events` appends a lifecycle event.
- `POST /api/strategy-engines/research/experiments/{experiment_id}/evaluations` stores a caller-computed diagnostic report snapshot and the trial IDs it covers.
- `GET /api/strategy-engines/research/experiments/{experiment_id}/governance` reports trial status, diagnostic coverage and governance completeness.

Each trial fingerprint is SHA-256 over canonical JSON containing strategy key/version, parameters, instrument/timeframe universe, data provenance and code revision. JSON keys are sorted and non-finite numbers are rejected. Re-registering the same fingerprint in the same experiment is idempotent; changing any fingerprinted input creates a distinct trial.

Experiment definitions, trial definitions, lifecycle events and evaluation snapshots are protected by SQLite triggers that reject updates and deletes. Status changes are represented only by new events. Allowed lifecycle transitions are registered → running → completed → selected, with rejected/discarded terminal paths; only one trial may be selected within an experiment at a time. A selected trial can be moved to discarded before another is selected.

Evaluation snapshots are append-only and support walk-forward, benchmark-relative, active-return bootstrap, CSCV/PBO and Deflated Sharpe diagnostics. The registry does not automatically run these calculations: callers attach the already-computed report and explicitly identify the trial IDs it covers. The governance endpoint checks that PBO and DSR snapshots cover the full registered trial universe, and that walk-forward, benchmark and bootstrap snapshots include the selected trial. It also requires exactly one selected trial and no trials left registered/running.

The governance readiness flag is a completeness checklist only. It does not independently validate report mathematics, authenticate code/data provenance, prove that every attempted variant was registered, rank strategies, approve deployment, or predict profitability. The stateless diagnostic endpoints remain available and are not automatically persisted. No market-data fetching, model fitting, strategy optimization, source-data mutation, broker writes or live execution are performed by the registry. Paper trading remains enabled and live execution remains disabled.


## Registry-backed walk-forward evaluation

Endpoint: `POST /api/strategy-engines/research/experiments/{experiment_id}/evaluate/walk-forward`

This workflow connects the chronological out-of-sample evaluator to the durable experiment registry. The request identifies one registered trial and supplies its completed walk-forward test folds, an optional separate untouched holdout, and the period annualization convention. The trial must belong to the experiment and have a lifecycle status of `completed` or `selected`; a merely registered or running trial cannot be evaluated through this endpoint.

The backend computes the report using the existing `evaluate_out_of_sample_folds` implementation and appends the resulting immutable `walk_forward` evaluation snapshot against that trial ID. The caller cannot submit a precomputed report through this workflow. Repeated evaluations create additional append-only snapshots; the governance report uses the latest snapshot for each diagnostic.

This is the first registry-integrated diagnostic. Benchmark-relative, active-return bootstrap, PBO/CSCV and DSR workflows remain separate follow-up integrations. The endpoint does not run strategy backtests, generate returns, verify upstream data provenance, prove that a holdout was untouched, or automatically select a trial. Caller-supplied returns must already be net of the intended costs, taxes, slippage and fill assumptions.

Paper trading remains enabled; live execution remains disabled.


## Registry-backed benchmark-relative evaluation

Endpoint: `POST /api/strategy-engines/research/experiments/{experiment_id}/evaluate/benchmark-relative`

This workflow computes paired benchmark-relative out-of-sample metrics with the existing benchmark evaluator and appends the result as an immutable `benchmark_relative` snapshot linked to one registered trial. The trial must belong to the experiment and have status `completed` or `selected`. Each fold must contain chronologically ordered observations with synchronized `timestamp`, `strategy_return_pct` and `benchmark_return_pct` values; folds must be chronological and non-overlapping.

The endpoint reports fold and pooled active return, beta, correlation, annualized arithmetic alpha, tracking error, information ratio and upside/downside capture where mathematically defined. Strategy returns should reflect intended costs, taxes, slippage, sizing and fill assumptions. The benchmark return convention and period annualization must be documented by the caller.

This workflow does not fetch benchmark data, align or repair observations, run strategy backtests, prove the benchmark is appropriate, or authenticate provenance. Repeated runs append snapshots; governance uses the latest snapshot for this diagnostic. Paper trading remains enabled; live execution remains disabled.



## Registry-backed bootstrap, PBO/CSCV and Deflated Sharpe

The experiment registry now exposes backend-computed diagnostic workflows:

- `POST /api/strategy-engines/research/experiments/{experiment_id}/evaluate/active-return-bootstrap` computes fold-aware paired active-return bootstrap uncertainty for one completed or selected trial and appends an immutable snapshot.
- `POST /api/strategy-engines/research/experiments/{experiment_id}/evaluate/backtest-overfitting` computes CSCV/PBO using a return matrix keyed by every registered trial ID. Every observation must contain exactly the full registered universe, and every trial must have a terminal lifecycle status. The snapshot records coverage of all registered trials.
- `POST /api/strategy-engines/research/experiments/{experiment_id}/evaluate/deflated-sharpe` computes DSR for the one selected trial using all registered trials. The registry must contain exactly one selected trial and every other trial must be explicitly discarded or rejected; unresolved or merely completed non-selected trials are not silently reclassified.

These workflows compute reports inside the backend and append immutable evaluation snapshots. They do not accept caller-authored reports, run strategy backtests, fetch or repair market data, infer missing trial variants, verify upstream return provenance, or alter trial definitions. PBO input keys must be exact registry trial IDs, making omitted registered candidates a validation error rather than a silent coverage gap. DSR uses the registry's persisted terminal statuses and selected trial identity.

Bootstrap uncertainty remains conditional on paired folds and the selected block length. PBO remains conditional on the complete set of registered attempts and caller-supplied synchronized returns. DSR remains conditional on the selected trial's return series and caller-supplied effective independent trial count. None is a profitability guarantee, p-value for future performance, or deployment approval. Governance readiness remains a completeness checklist. Paper trading remains enabled; live execution remains disabled.


## Automated quantitative backtest trial and run lifecycle

\`POST /api/quantitative/registered-backtest\` executes the existing close-to-close research baseline while automatically registering its strategy variant and a distinct execution attempt. If no \`experiment_id\` is supplied, the endpoint creates an experiment; supply the same experiment ID on subsequent calls to compare variants under one research objective. The variant fingerprint includes the strategy/version, fee and slippage assumptions, symbol/timeframe universe, candle-payload digest and caller-declared code revision.

A trial represents a strategy variant. A run represents one invocation of the backtest. Repeating an identical variant therefore reuses its immutable trial identity but creates a new run ID. Each run has append-only \`registered → running → completed/failed\` events, and failed attempts remain visible rather than disappearing from the research record. Retrieve a run with \`GET /api/quantitative/research-runs/{run_id}\`.

The run registry stores lifecycle metadata and a SHA-256 digest of the computed result, not the full result payload or raw candle series. The endpoint returns the backtest result to the caller. The candle digest identifies the submitted payload but does not authenticate its upstream source; the code revision is caller-declared and is not independently verified. The existing stateless backtest endpoints remain available and are not automatically registered.

This is the first automated connection between an actual backtest execution and the experiment registry. It does not yet automatically generate synchronized multi-trial return matrices, execute all strategy variants in a batch, calculate the complete governance diagnostics, or select a winning trial. Those require a common strategy-runner contract and verified return-series persistence. Paper trading remains enabled; live execution remains disabled.
