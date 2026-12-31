# Unified Equity Intelligence

## Endpoint

`POST /api/strategy-engines/equity/unified`

This is a read-only aggregation endpoint. It combines independently computed inputs;
it does not fetch candles, calculate a new timeframe from another timeframe, query a
broker, or place orders.

Example request shape:

```json
{
  "features": {
    "price": 110,
    "atr": 2,
    "ema_fast": 108,
    "ema_slow": 104,
    "rsi": 61,
    "macd_histogram": 1.2,
    "relative_volume": 1.8,
    "previous_close": 109,
    "adx": 24,
    "data_quality": {
      "feature_coverage": 0.9,
      "freshness_ok": true
    }
  },
  "microstructure": {
    "signal": {
      "score": 55,
      "data_quality": 0.75,
      "evidence": ["ORB breakout"],
      "risks": []
    }
  },
  "timeframe_alignment": {
    "state": "confirmed_bullish",
    "available_timeframe_count": 3
  },
  "market_context": {
    "regime": "bullish",
    "regime_score": 40,
    "component_coverage_pct": 80,
    "sector_relative_strength_pct": 2
  }
}
```

The caller should supply the feature map from the shared feature snapshot, the
microstructure response from `/equity/microstructure`, independent-timeframe
alignment from the existing multi-timeframe analyzer, and market regime output
from `/api/market-intelligence/analyze`. The market context may include an optional
symbol-sector relative-strength value when the caller has a verified mapping.

## Aggregation

| Component | Nominal weight |
|---|---:|
| Equity technical engine | 45% |
| Session microstructure | 25% |
| Independent timeframe alignment | 20% |
| Market regime / sector context | 10% |

Weights are renormalized over available, quality-adjusted components. Missing
components do not cast neutral votes. The generic feature snapshot VWAP is excluded
from the equity technical score because it is not guaranteed to be session anchored;
session VWAP is represented only through the session-aware microstructure result.

A conflicting multi-timeframe state forces HOLD. A stale feature snapshot forces
HOLD. Opposing market regime context reduces the aggregate score and is exposed as
a risk rather than silently reversing the stock-level signal. Insufficient coverage
also forces HOLD.

## Risk and interpretation

For directional results, entry is the supplied latest close, stop distance is
1.5 × supplied ATR, and target references are 2 × and 3 × that stop distance.
These are research references, not executable orders or fill assumptions.

Confidence is a heuristic function of aggregate score strength and input coverage.
It is not a calibrated probability, expected return, or probability of profit.
The volume profile remains the candle-typical-price approximation documented by
the microstructure module, not true exchange volume-at-price.

The endpoint always returns `paper_trading=true`, `live_execution_enabled=false`,
and `orders_placed=false`.
