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
