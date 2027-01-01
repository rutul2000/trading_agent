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
