"""Validated OHLCV feature engineering shared by the strategy engines.

This module is deterministic and provider-agnostic. It never fetches data or
places orders; callers must supply candles from a trusted market-data adapter.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

import numpy as np
import pandas as pd


REQUIRED_COLUMNS = ("open", "high", "low", "close", "volume")


@dataclass(frozen=True)
class FeatureSnapshot:
    symbol: str
    timeframe: str
    as_of: str | None
    features: dict[str, float | None]
    data_quality: dict[str, Any]


def _number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if np.isfinite(result) else None


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    loss = -delta.clip(upper=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = gain / loss.replace(0, np.nan)
    result = 100 - (100 / (1 + rs))
    result = result.mask((loss == 0) & (gain > 0), 100)
    result = result.mask((gain == 0) & (loss > 0), 0)
    return result


def build_feature_snapshot(
    candles: list[Mapping[str, Any]] | pd.DataFrame,
    symbol: str,
    timeframe: str,
    *,
    now: datetime | None = None,
    max_age_seconds: int | None = None,
) -> FeatureSnapshot:
    """Build common indicators and explicit completeness/freshness diagnostics."""
    if not symbol or not timeframe:
        raise ValueError("symbol and timeframe are required")
    frame = pd.DataFrame(candles).copy()
    missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"Missing required OHLCV columns: {', '.join(missing)}")
    if frame.empty:
        raise ValueError("At least one candle is required")

    for column in REQUIRED_COLUMNS:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=list(REQUIRED_COLUMNS))
    frame = frame[(frame["volume"] >= 0) & (frame["low"] > 0)]
    frame = frame[(frame["high"] >= frame["low"]) &
                  (frame["high"] >= frame[["open", "close"]].max(axis=1)) &
                  (frame["low"] <= frame[["open", "close"]].min(axis=1))]
    if frame.empty:
        raise ValueError("No valid OHLCV candles remain after validation")
    if "time" in frame.columns:
        frame["_time"] = pd.to_datetime(frame["time"], errors="coerce", utc=True, unit="s")
        # ISO strings are also accepted when numeric epoch conversion fails.
        bad = frame["_time"].isna()
        if bad.any():
            frame.loc[bad, "_time"] = pd.to_datetime(frame.loc[bad, "time"], errors="coerce", utc=True)
        frame = frame.dropna(subset=["_time"]).sort_values("_time").drop_duplicates("_time", keep="last")
    else:
        frame = frame.reset_index(drop=True)

    close, high, low, volume = frame["close"], frame["high"], frame["low"], frame["volume"]
    ema20 = close.ewm(span=20, adjust=False, min_periods=20).mean()
    ema50 = close.ewm(span=50, adjust=False, min_periods=50).mean()
    tr = pd.concat([(high - low), (high - close.shift()).abs(),
                    (low - close.shift()).abs()], axis=1).max(axis=1)
    atr14 = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    ema12 = close.ewm(span=12, adjust=False, min_periods=12).mean()
    ema26 = close.ewm(span=26, adjust=False, min_periods=26).mean()
    macd = ema12 - ema26
    macd_signal = macd.ewm(span=9, adjust=False, min_periods=9).mean()
    avg_volume = volume.rolling(20, min_periods=10).mean()
    typical = (high + low + close) / 3
    cumulative_volume = volume.cumsum().replace(0, np.nan)
    vwap = (typical * volume).cumsum() / cumulative_volume

    last = frame.iloc[-1]
    def last_value(series: pd.Series) -> float | None:
        return _number(series.iloc[-1]) if len(series) else None

    as_of = None
    age = None
    if "_time" in frame.columns:
        timestamp = frame["_time"].iloc[-1].to_pydatetime()
        as_of = timestamp.isoformat()
        reference = now or datetime.now(timezone.utc)
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=timezone.utc)
        age = max(0.0, (reference.astimezone(timezone.utc) - timestamp).total_seconds())

    valid_count = len(frame)
    freshness_ok = max_age_seconds is None or age is None or age <= max_age_seconds
    features = {
        "price": _number(last["close"]),
        "atr": last_value(atr14),
        "ema_fast": last_value(ema20),
        "ema_slow": last_value(ema50),
        "rsi": last_value(_rsi(close)),
        "macd_histogram": last_value(macd - macd_signal),
        "relative_volume": (last_value(volume / avg_volume.replace(0, np.nan))),
        "vwap": last_value(vwap),
        "previous_close": _number(close.iloc[-2]) if len(close) > 1 else None,
    }
    available = sum(value is not None for value in features.values())
    return FeatureSnapshot(
        symbol=symbol.upper(), timeframe=timeframe, as_of=as_of,
        features=features,
        data_quality={
            "valid_candles": valid_count,
            "required_for_full_indicators": 50,
            "feature_coverage": round(available / len(features), 3),
            "freshness_ok": freshness_ok,
            "age_seconds": round(age, 1) if age is not None else None,
            "warnings": (["Latest candle is stale for the configured threshold."]
                         if not freshness_ok else []) +
                        (["History is shorter than 50 candles; some indicators are unavailable."]
                         if valid_count < 50 else []),
        },
    )
