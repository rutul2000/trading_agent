# Strategy Engine Architecture

The platform is organized around a common, read-only market-data and feature layer,
four independent strategy engines, and one shared recommendation/risk layer.

```text
Kite CLI (read-only) + validated instrument/history providers
                         |
             Common market data layer
                         |
       Normalized candles, quotes and feature snapshots
          |              |             |             |
      Equity engine  Options engine  Futures engine  Market engine
          \              |             |             /
            Shared recommendation + risk engine
                         |
       BUY / SELL / HOLD, score, confidence, evidence,
             entry, stop, targets and risk warnings
                         |
                Paper trading only
```

## Engine responsibilities

- **Equity:** multi-timeframe EMA/trend alignment, RSI/MACD momentum, VWAP,
  relative volume, ADX and ATR. Supports intraday, swing and positional inputs.
- **Options:** PCR/OI, OI changes, IV regime, max-pain context and liquidity.
  A CE/PE contract may only be proposed when a fresh, verified chain includes
  expiry, strike, option type, bid/ask and lot size. The engine does not infer
  or fabricate a contract from directional signals.
- **Futures:** price/OI buildup classification, spot-futures basis, volume,
  rollover participation and expiry proximity. Instrument identity and expiry
  must be verified before a tradable contract can be surfaced.
- **Market:** index trend, advance/decline, percentage above moving averages,
  sector relative strength, India VIX and institutional-flow context.

## Recommendation and risk

The shared layer combines only engines with available, quality-scored data.
Weights are renormalized over available engines; absent options data is not
silently scored as neutral. Direction thresholds are configurable. Confidence
is a heuristic combination of signal strength and data coverage, not a
statistical probability of success. ATR-based stop and target references are
produced only when both a valid entry and ATR are available.

## Accuracy and validation

No fixed accuracy target is promised. Evaluate each engine and combined model
with chronological train/validation/test splits, walk-forward testing, costs,
slippage, liquidity filters and market-regime breakdowns. Track win rate,
expectancy, profit factor, Sharpe/Sortino, maximum drawdown, calibration and
trade count. Do not tune thresholds on the final holdout set.

## Safety and data integrity

All engines are pure analysis components: they do not connect to a broker or
place orders. Kite CLI remains read-only. Missing, stale or unverified contract
data must lower data quality or block contract-level recommendations. Paper
trading remains enabled and live execution remains disabled.


## Shared feature and evaluation APIs

- `POST /api/strategy-engines/features` validates supplied OHLCV candles and
  returns EMA(20/50), RSI(14), MACD histogram, ATR(14), relative volume and
  cumulative VWAP, together with candle-count, feature-coverage and freshness
  diagnostics. It is provider-agnostic and does not fetch market data itself.
- `POST /api/strategy-engines/performance-metrics` calculates trade win rate,
  profit factor, expectancy, maximum drawdown and unannualized period Sharpe
  from caller-supplied chronological returns. It does not claim that supplied
  returns are a verified backtest.

The feature layer rejects malformed OHLCV rows and never silently fills missing
indicator values. The caller remains responsible for session-aware freshness
thresholds and for ensuring candles are adjusted/ordered consistently.

## Deliberate implementation boundary

This PR supplies the reusable analysis foundation, not completed provider
adapters or production-grade strategy validation. The current engine endpoint
accepts normalized feature payloads. Live option-chain/Greeks, futures OI and
rollover, market breadth/sector data, FII/DII feeds, multi-timeframe candle
aggregation, walk-forward backtesting and paper-portfolio integration remain
separate follow-on work. No live broker execution is introduced.


## Quantitative strategy research API

The consolidated branch adds a separate OHLCV research pipeline:

- `POST /api/quantitative/analyze`: validates supplied candles and returns independent trend/momentum, mean-reversion, breakout/structure, volatility-expansion and volume-flow model outputs, a transparent rule-based market regime, and a regime-weighted ensemble.
- `POST /api/quantitative/backtest`: chronological close-to-close baseline. Each bar's signal is calculated using history through that bar and applied to the next close-to-close return. Fee and slippage assumptions are explicit.
- `GET /api/quantitative/stored/analyze?symbol=RELIANCE&timeframe=5minute&limit=500`: evaluates the latest candles already stored by the existing Kite CLI history route.
- `GET /api/quantitative/stored/backtest?symbol=RELIANCE&timeframe=5minute&limit=1000`: backtests stored candles with configurable fee/slippage basis points.

The quantitative feature snapshot includes EMA20/50/100/200, RSI, MACD histogram, ATR, ADX/+DI/-DI, Bollinger width/%B, relative volume, VWAP, Donchian boundaries, ROC, z-score, per-bar realized volatility, CCI, Stochastic RSI, lag-one autocorrelation, absolute-return volatility clustering, a rolling mean-shift diagnostic and an experimental rescaled-range Hurst estimate.

### Known research limitations

- The first regime classifier is an interpretable rule baseline, not an HMM. HMM/clustering and model selection need a separate trained, walk-forward validated research module.
- The Hurst value is experimental and must not be treated as a predictive signal.
- Opening-range breakout, volume profile/value area, Fibonacci, pivot-based structure and failed-breakout retest logic require session-aware swing/profile implementations.
- Multi-timeframe confirmation needs independent candle histories for each timeframe; it is not inferred by resampling one incomplete series.
- Option Greeks, IV skew/term structure, gamma exposure and contract ranking need verified option-chain snapshots and underlying/expiry data. The existing options engine is directional context only.
- Futures calendar spreads, rollover history and contract-level OI need verified historical derivatives data.
- Index/sector breadth, VIX and FII/DII data require independently verified feeds. These are not synthesized from an individual equity's OHLCV.
- ML models, SHAP, calibrated probabilities and final holdout reporting are not included in this baseline.
- Backtest is a transparent research baseline, not a production fill simulator. It does not model intrabar stop/target execution, partial fills, market impact, taxes, funding, contract lot sizing or portfolio capital constraints. Do not use its results as a live-performance claim.
- Dashboard integration and authenticated provider-feed verification remain acceptance tasks. Stored endpoints operate only on locally persisted candles and return an explicit error when there is insufficient history.

No live execution is added. Paper-only safety flags remain explicit.


## Backtest metric definitions (consolidated research update)

The close-to-close report now separates two statistical units:

- **Bar metrics** describe each evaluated bar, including active-bar win rate,
  bar-level profit factor, per-bar expectancy and unannualized Sharpe/Sortino.
- **Trade metrics** aggregate each consecutive directional position from entry
  through exit/reversal, including entry and exit cost assumptions, trade win
  rate, trade profit factor, expectancy and average winning/losing trade.
- **Risk and activity** includes maximum drawdown, return-to-maximum-drawdown
  (not annualized Calmar), exposure percentage, turnover per evaluated bar and
  position-change events.
- Sample warnings call out fewer than 250 evaluated bars or fewer than 30
  completed directional trades. These are caution thresholds, not proof of
  statistical significance.

The top-level legacy metric keys remain for compatibility; new consumers should
prefer the explicitly named nested groups. A reversal is treated as closing the
prior directional trade and opening a new one. Costs are charged on both sides
of a reversal. A flat transition charges the closing side to the trade being
closed.

## Historical depth and multi-timeframe data boundary

Stored endpoints can only analyze candles already persisted in the local
database. Requesting 500 or 1,000 candles does not create missing history; the
response must expose the actual available candle count. The current environment
has previously returned only 120 stored RELIANCE 5-minute candles, which is
insufficient for a 1,000-bar backtest. Expanding persistence requires a verified
historical-data ingestion path, instrument-token mapping, exchange-session
handling, duplicate/upsert policy and provider rate-limit handling. No synthetic
candles or assumed Kite history capabilities are used.

Multi-timeframe confirmation must use independently retrieved and validated
5-minute, 15-minute, hourly and daily candle series. Until those series are
available and freshness-checked independently, the engine must not infer
higher-timeframe confirmation by resampling the short local series.


## Independent multi-timeframe research endpoint

`GET /api/quantitative/stored/multi-timeframe?symbol=RELIANCE&timeframes=5minute,15minute,60minute,day&limit=500`
loads each requested timeframe from its own persisted candle rows. It does not
resample or synthesize higher-timeframe candles. Each series is independently
checked for minimum history and freshness; unavailable, invalid or stale series
are excluded from directional alignment. The alignment diagnostic requires at
least two available timeframe series to agree directionally. Conflicting,
neutral or insufficient evidence returns HOLD / unconfirmed. The default
freshness ceiling is configurable with `max_age_hours`; users should tune it
to the instrument and timeframe and account for market holidays and session
closures. This is a diagnostic, not a calibrated probability or an order
instruction.


## Stored candle quality diagnostics

`GET /api/quantitative/stored/data-quality?symbol=RELIANCE&timeframe=5minute&limit=500&max_age_hours=24`
reports the number of persisted candles, unique timestamps, requested-history
coverage, duplicate/out-of-order timestamps, OHLCV integrity failures,
potential missing intraday bars within the same NSE trading session and latest
candle freshness. The endpoint is read-only. It does not repair data, resample
timeframes or create synthetic candles. Overnight and cross-session gaps are
not treated as missing intraday bars. A healthy status means no detected issue
within the requested sample and configured checks; it is not proof that the
provider supplied every exchange event.
