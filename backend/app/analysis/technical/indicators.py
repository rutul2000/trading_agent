"""Robust technical indicators implemented with pandas/numpy.

The public result shape is intentionally stable for the API and strategy callers.
Optional indicators return None when the available history is insufficient.
"""
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional
import math

import numpy as np
import pandas as pd


class TrendDirection(Enum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"


@dataclass
class IndicatorResult:
    name: str
    value: Any
    signal: TrendDirection = TrendDirection.NEUTRAL
    metadata: Dict = None

    def __post_init__(self):
        if self.metadata is None:
            self.metadata = {}


def _finite(value):
    """Convert pandas/numpy scalars to JSON-safe Python values."""
    if isinstance(value, dict):
        return {str(k): _finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(v) for v in value]
    if value is None or value is pd.NA:
        return None
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float, int)):
        number = float(value)
        return number if math.isfinite(number) else None
    return value


class TechnicalIndicators:
    """Compute a consistent set of technical indicators without fragile
    third-party column-name assumptions.
    """

    REQUIRED = ("open", "high", "low", "close", "volume")

    def compute_all(self, df: pd.DataFrame) -> Dict[str, IndicatorResult]:
        data = self._prepare(df)
        if data.empty:
            return {}
        results: Dict[str, IndicatorResult] = {}
        results.update(self._compute_trend_indicators(data))
        results.update(self._compute_momentum_indicators(data))
        results.update(self._compute_volatility_indicators(data))
        results.update(self._compute_volume_indicators(data))
        results.update(self._compute_support_resistance(data))
        # Normalize every result centrally so no NaN/NumPy scalar leaks to FastAPI.
        for item in results.values():
            item.value = _finite(item.value)
            item.metadata = _finite(item.metadata)
        return results

    def _prepare(self, df: pd.DataFrame) -> pd.DataFrame:
        if df is None or not isinstance(df, pd.DataFrame) or df.empty:
            return pd.DataFrame(columns=self.REQUIRED)
        missing = [c for c in self.REQUIRED if c not in df.columns]
        if missing:
            raise ValueError("Candles missing required columns: " + ", ".join(missing))
        out = df.copy()
        for col in self.REQUIRED:
            out[col] = pd.to_numeric(out[col], errors="coerce")
        out = out.replace([np.inf, -np.inf], np.nan)
        out = out.dropna(subset=["high", "low", "close"])
        out = out[(out["high"] >= out["low"]) & (out["close"] > 0)]
        if "volume" not in out:
            out["volume"] = 0.0
        out["volume"] = out["volume"].fillna(0).clip(lower=0)
        return out.sort_index()

    @staticmethod
    def _last(series):
        if not isinstance(series, pd.Series) or series.empty:
            return None
        value = series.iloc[-1]
        return float(value) if pd.notna(value) and np.isfinite(value) else None

    @staticmethod
    def _result(name, value, signal=TrendDirection.NEUTRAL, metadata=None):
        return IndicatorResult(name, _finite(value), signal, _finite(metadata or {}))

    @staticmethod
    def _signal(price, reference):
        if price is None or reference is None:
            return TrendDirection.NEUTRAL
        if price > reference:
            return TrendDirection.BULLISH
        if price < reference:
            return TrendDirection.BEARISH
        return TrendDirection.NEUTRAL

    def _compute_trend_indicators(self, df):
        out = {}
        close, high, low = df.close, df.high, df.low
        price = self._last(close)
        for period in (5,  9, 10, 20, 21, 50, 100, 200):
            sma = self._sma(close, period)
            ema = self._ema(close, period)
            sv, ev = self._last(sma), self._last(ema)
            out[f"SMA_{period}"] = self._result(f"SMA_{period}", sv, self._signal(price, sv))
            out[f"EMA_{period}"] = self._result(f"EMA_{period}", ev, self._signal(price, ev))
        fast, slow = self._ema(close, 9), self._ema(close, 21)
        fv, sv = self._last(fast), self._last(slow)
        if fv is not None and sv is not None:
            cross = "none"
            if len(fast) > 1 and len(slow) > 1:
                pfast, pslow = fast.iloc[-2], slow.iloc[-2]
                if pd.notna(pfast) and pd.notna(pslow):
                    if pfast <= pslow and fv > sv:
                        cross = "bullish_cross"
                    elif pfast >= pslow and fv < sv:
                        cross = "bearish_cross"
            out["EMA_9_21_CROSS"] = self._result(
                "EMA_9_21_CROSS", {"fast": fv, "slow": sv},
                TrendDirection.BULLISH if fv > sv else TrendDirection.BEARISH,
                {"crossover": cross})
        macd = self._macd(close)
        if macd:
            out["MACD"] = self._result("MACD", macd,
                TrendDirection.BULLISH if macd["macd"] > macd["signal"] else TrendDirection.BEARISH)
        adx = self._adx(high, low, close)
        if adx:
            direction = (TrendDirection.BULLISH if adx["adx"] > 25 and adx["plus_di"] > adx["minus_di"]
                         else TrendDirection.BEARISH if adx["adx"] > 25 and adx["minus_di"] > adx["plus_di"]
                         else TrendDirection.NEUTRAL)
            out["ADX"] = self._result("ADX", adx, direction)
        st = self._supertrend(high, low, close)
        if st:
            out["SUPERTREND"] = self._result("SUPERTREND", st,
                TrendDirection.BULLISH if st["trend"] == "up" else TrendDirection.BEARISH)
        ichi = self._ichimoku(high, low, close)
        if ichi:
            out["ICHIMOKU"] = self._result("ICHIMOKU", ichi,
                TrendDirection.BULLISH if ichi["price_above_cloud"] else TrendDirection.BEARISH)
        psar = self._psar(high, low, close)
        psar_value = self._last(psar)
        if psar_value is not None:
            out["PSAR"] = self._result("PSAR", psar_value, self._signal(price, psar_value))
        return out

    def _compute_momentum_indicators(self, df):
        out = {}
        close, high, low, volume = df.close, df.high, df.low, df.volume
        rsi = self._last(self._rsi(close, 14))
        if rsi is not None:
            out["RSI_14"] = self._result("RSI_14", rsi,
                TrendDirection.BULLISH if rsi < 30 else TrendDirection.BEARISH if rsi > 70 else TrendDirection.NEUTRAL,
                {"oversold": rsi < 30, "overbought": rsi > 70})
        stoch = self._stochastic(high, low, close)
        if stoch:
            out["STOCHASTIC"] = self._result("STOCHASTIC", stoch,
                TrendDirection.BULLISH if stoch["k"] < 20 else TrendDirection.BEARISH if stoch["k"] > 80 else TrendDirection.NEUTRAL)
        for name, series, lower, upper in (
            ("WILLIAMS_R", self._williams_r(high, low, close), -80, -20),
            ("CCI", self._cci(high, low, close), -100, 100),
            ("MFI", self._mfi(high, low, close, volume), 20, 80),
            ("ROC_10", self._roc(close, 10), 0, 0),
            ("MOMENTUM_10", self._momentum(close, 10), 0, 0)):
            value = self._last(series)
            if value is None:
                continue
            signal = (TrendDirection.BULLISH if value < lower else TrendDirection.BEARISH if value > upper
                      else TrendDirection.NEUTRAL) if lower != upper else (
                      TrendDirection.BULLISH if value > 0 else TrendDirection.BEARISH if value < 0 else TrendDirection.NEUTRAL)
            out[name] = self._result(name, value, signal)
        return out

    def _compute_volatility_indicators(self, df):
        out = {}
        close, high, low = df.close, df.high, df.low
        bb = self._bollinger_bands(close)
        price = self._last(close)
        if bb:
            signal = TrendDirection.BULLISH if price < bb["lower"] else TrendDirection.BEARISH if price > bb["upper"] else TrendDirection.NEUTRAL
            out["BOLLINGER_BANDS"] = self._result("BOLLINGER_BANDS", bb, signal,
                {"squeeze": bb["bandwidth"] < 0.1, "position": bb["percent_b"]})
        kc = self._keltner_channels(high, low, close)
        if kc:
            signal = TrendDirection.BULLISH if price < kc["lower"] else TrendDirection.BEARISH if price > kc["upper"] else TrendDirection.NEUTRAL
            out["KELTNER_CHANNELS"] = self._result("KELTNER_CHANNELS", kc, signal)
        dc = self._donchian_channels(high, low)
        if dc:
            signal = TrendDirection.BULLISH if price >= dc["upper"] else TrendDirection.BEARISH if price <= dc["lower"] else TrendDirection.NEUTRAL
            out["DONCHIAN_CHANNELS"] = self._result("DONCHIAN_CHANNELS", dc, signal)
        atr = self._last(self._atr(high, low, close))
        if atr is not None:
            out["ATR_14"] = self._result("ATR_14", atr, metadata={"atr_pct": atr / price * 100 if price else None})
        std = self._last(self._stddev(close, 20))
        if std is not None:
            out["STDDEV_20"] = self._result("STDDEV_20", std)
        return out

    def _compute_volume_indicators(self, df):
        out = {}
        close, high, low, volume = df.close, df.high, df.low, df.volume
        obv = self._obv(close, volume)
        ov = self._last(obv)
        if ov is not None:
            previous = self._last(obv.iloc[:-1]) if len(obv) > 1 else None
            out["OBV"] = self._result("OBV", ov, self._signal(ov, previous))
        vwap = self._last(self._vwap(high, low, close, volume))
        if vwap is not None:
            out["VWAP"] = self._result("VWAP", vwap, self._signal(self._last(close), vwap))
        vol_sma = self._last(self._sma(volume, 20))
        if vol_sma is not None:
            ratio = float(volume.iloc[-1] / vol_sma) if vol_sma > 0 else None
            out["VOLUME_SMA_20"] = self._result("VOLUME_SMA_20", vol_sma, metadata={"volume_ratio": ratio})
        cmf = self._last(self._cmf(high, low, close, volume))
        if cmf is not None:
            out["CMF"] = self._result("CMF", cmf,
                TrendDirection.BULLISH if cmf > .1 else TrendDirection.BEARISH if cmf < -.1 else TrendDirection.NEUTRAL)
        fi = self._last(self._force_index(close, volume))
        if fi is not None:
            out["FORCE_INDEX"] = self._result("FORCE_INDEX", fi,
                TrendDirection.BULLISH if fi > 0 else TrendDirection.BEARISH if fi < 0 else TrendDirection.NEUTRAL)
        return out

    def _compute_support_resistance(self, df):
        out = {}
        high, low, close = df.high, df.low, df.close
        pivot = self._pivot_points(high, low, close)
        if pivot:
            out["PIVOT_POINTS"] = self._result("PIVOT_POINTS", pivot, metadata={"current_price": self._last(close)})
        fib = self._fibonacci_retracements(high, low)
        if fib:
            out["FIBONACCI"] = self._result("FIBONACCI", fib, metadata={"current_price": self._last(close)})
        recent_high = self._finite(high.tail(20).max())
        recent_low = self._finite(low.tail(20).min())
        out["RECENT_HIGH_20"] = self._result("RECENT_HIGH_20", recent_high)
        out["RECENT_LOW_20"] = self._result("RECENT_LOW_20", recent_low)
        return out

    def _sma(self, s, period):
        return s.rolling(period, min_periods=period).mean()

    def _ema(self, s, period):
        return s.ewm(span=period, adjust=False, min_periods=period).mean()

    def _rsi(self, s, period=14):
        delta = s.diff()
        gain = delta.clip(lower=0).ewm(alpha=1/period, adjust=False, min_periods=period).mean()
        loss = (-delta.clip(upper=0)).ewm(alpha=1/period, adjust=False, min_periods=period).mean()
        rs = gain / loss.replace(0, np.nan)
        result = 100 - 100 / (1 + rs)
        result = result.mask((loss == 0) & (gain > 0), 100)
        result = result.mask((gain == 0) & (loss > 0), 0)
        return result

    def _atr(self, high, low, close, period=14):
        prev = close.shift(1)
        tr = pd.concat([(high-low), (high-prev).abs(), (low-prev).abs()], axis=1).max(axis=1)
        return tr.ewm(alpha=1/period, adjust=False, min_periods=period).mean()

    def _macd(self, s, fast=12, slow=26, signal=9):
        if len(s) < slow + signal:
            return None
        line = self._ema(s, fast) - self._ema(s, slow)
        sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
        values = [self._last(x) for x in (line, sig, line-sig)]
        if any(x is None for x in values):
            return None
        return {"macd": values[0], "signal": values[1], "histogram": values[2]}

    def _adx(self, high, low, close, period=14):
        if len(close) < period * 2:
            return None
        up, down = high.diff(), -low.diff()
        plus_dm = up.where((up > down) & (up > 0), 0.0)
        minus_dm = down.where((down > up) & (down > 0), 0.0)
        atr = self._atr(high, low, close, period)
        plus = 100 * plus_dm.ewm(alpha=1/period, adjust=False, min_periods=period).mean() / atr
        minus = 100 * minus_dm.ewm(alpha=1/period, adjust=False, min_periods=period).mean() / atr
        dx = 100 * (plus-minus).abs() / (plus+minus).replace(0, np.nan)
        adx = dx.ewm(alpha=1/period, adjust=False, min_periods=period).mean()
        vals = [self._last(x) for x in (adx, plus, minus)]
        return {"adx": vals[0], "plus_di": vals[1], "minus_di": vals[2]} if all(v is not None for v in vals) else None

    def _supertrend(self, high, low, close, period=10, multiplier=3.0):
        atr = self._atr(high, low, close, period)
        if self._last(atr) is None:
            return None
        mid = (high + low) / 2
        upper, lower = mid + multiplier*atr, mid - multiplier*atr
        final_upper, final_lower = upper.copy(), lower.copy()
        trend = pd.Series(index=close.index, dtype=float)
        st = pd.Series(index=close.index, dtype=float)
        trend.iloc[0] = 1
        for i in range(1, len(close)):
            if pd.isna(final_upper.iloc[i-1]) or pd.isna(final_lower.iloc[i-1]):
                trend.iloc[i] = trend.iloc[i-1]
                continue
            final_upper.iloc[i] = (min(upper.iloc[i], final_upper.iloc[i-1])
                                   if close.iloc[i-1] <= final_upper.iloc[i-1] else upper.iloc[i])
            final_lower.iloc[i] = (max(lower.iloc[i], final_lower.iloc[i-1])
                                   if close.iloc[i-1] >= final_lower.iloc[i-1] else lower.iloc[i])
            if close.iloc[i] > final_upper.iloc[i-1]:
                trend.iloc[i] = 1
            elif close.iloc[i] < final_lower.iloc[i-1]:
                trend.iloc[i] = -1
            else:
                trend.iloc[i] = trend.iloc[i-1]
            st.iloc[i] = final_lower.iloc[i] if trend.iloc[i] > 0 else final_upper.iloc[i]
        value = self._last(st)
        return {"value": value, "trend": "up" if trend.iloc[-1] > 0 else "down"} if value is not None else None

    def _ichimoku(self, high, low, close):
        if len(close) < 52:
            return None
        tenkan = (high.rolling(9).max() + low.rolling(9).min()) / 2
        kijun = (high.rolling(26).max() + low.rolling(26).min()) / 2
        span_a = (tenkan + kijun) / 2
        span_b = (high.rolling(52).max() + low.rolling(52).min()) / 2
        vals = [self._last(x) for x in (tenkan, kijun, span_a, span_b)]
        if any(v is None for v in vals):
            return None
        return {"tenkan": vals[0], "kijun": vals[1], "senkou_a": vals[2],
                "senkou_b": vals[3], "chikou": self._last(close.shift(26)),
                "price_above_cloud": bool(self._last(close) > max(vals[2], vals[3]))}

    def _psar(self, high, low, close, af=0.02, max_af=0.2):
        """Wilder Parabolic SAR as a one-dimensional Series."""
        n = len(close)
        result = pd.Series(np.nan, index=close.index, dtype=float)
        if n < 2:
            return result
        rising = close.iloc[1] >= close.iloc[0]
        sar = float(low.iloc[0] if rising else high.iloc[0])
        extreme = float(high.iloc[1] if rising else low.iloc[1])
        acceleration = af
        result.iloc[0] = sar
        for i in range(1, n):
            sar = sar + acceleration * (extreme - sar)
            if rising:
                sar = min(sar, float(low.iloc[i-1]))
                if i > 1:
                    sar = min(sar, float(low.iloc[i-2]))
                if low.iloc[i] < sar:
                    rising, sar, extreme, acceleration = False, extreme, float(low.iloc[i]), af
                elif high.iloc[i] > extreme:
                    extreme, acceleration = float(high.iloc[i]), min(max_af, acceleration + af)
            else:
                sar = max(sar, float(high.iloc[i-1]))
                if i > 1:
                    sar = max(sar, float(high.iloc[i-2]))
                if high.iloc[i] > sar:
                    rising, sar, extreme, acceleration = True, extreme, float(high.iloc[i]), af
                elif low.iloc[i] < extreme:
                    extreme, acceleration = float(low.iloc[i]), min(max_af, acceleration + af)
            result.iloc[i] = sar
        return result

    def _stochastic(self, high, low, close, k_period=14, d_period=3):
        if len(close) < k_period + d_period - 1:
            return None
        lowest, highest = low.rolling(k_period).min(), high.rolling(k_period).max()
        spread = (highest-lowest).replace(0, np.nan)
        k = 100*(close-lowest)/spread
        kval, dval = self._last(k), self._last(k.rolling(d_period).mean())
        return {"k": kval, "d": dval} if kval is not None and dval is not None else None

    def _williams_r(self, high, low, close, period=14):
        spread = (high.rolling(period).max()-low.rolling(period).min()).replace(0, np.nan)
        return -100*(high.rolling(period).max()-close)/spread

    def _cci(self, high, low, close, period=20):
        tp = (high+low+close)/3
        mean = tp.rolling(period).mean()
        mad = tp.rolling(period).apply(lambda x: np.mean(np.abs(x-np.mean(x))), raw=True)
        return (tp-mean)/(0.015*mad.replace(0, np.nan))

    def _mfi(self, high, low, close, volume, period=14):
        tp = (high+low+close)/3
        flow = tp*volume
        positive = flow.where(tp > tp.shift(1), 0).rolling(period).sum()
        negative = flow.where(tp < tp.shift(1), 0).rolling(period).sum()
        ratio = positive/negative.replace(0, np.nan)
        result = 100-100/(1+ratio)
        return result.mask((negative == 0) & (positive > 0), 100)

    def _roc(self, series, period=10):
        base = series.shift(period).replace(0, np.nan)
        return (series-base)/base*100

    def _momentum(self, series, period=10):
        return series-series.shift(period)

    def _bollinger_bands(self, series, period=20, std_dev=2):
        middle, std = series.rolling(period).mean(), series.rolling(period).std()
        upper, lower = middle+std_dev*std, middle-std_dev*std
        u, m, l = self._last(upper), self._last(middle), self._last(lower)
        if any(v is None for v in (u, m, l)) or u == l or m == 0:
            return None
        price = self._last(series)
        return {"upper":u,"middle":m,"lower":l,"bandwidth":(u-l)/m,"percent_b":(price-l)/(u-l)}

    def _keltner_channels(self, high, low, close, period=20, multiplier=2):
        middle = self._ema(close, period)
        atr = self._atr(high, low, close, period)
        m, a = self._last(middle), self._last(atr)
        return {"upper":m+multiplier*a,"middle":m,"lower":m-multiplier*a} if m is not None and a is not None else None

    def _donchian_channels(self, high, low, period=20):
        u, l = self._last(high.rolling(period).max()), self._last(low.rolling(period).min())
        return {"upper":u,"middle":(u+l)/2,"lower":l} if u is not None and l is not None else None

    def _stddev(self, series, period=20):
        return series.rolling(period).std()

    def _obv(self, close, volume):
        direction = np.sign(close.diff()).fillna(0)
        return (direction*volume).cumsum()

    def _vwap(self, high, low, close, volume):
        typical = (high+low+close)/3
        denominator = volume.cumsum().replace(0, np.nan)
        return (typical*volume).cumsum()/denominator

    def _cmf(self, high, low, close, volume, period=20):
        spread = (high-low).replace(0, np.nan)
        multiplier = ((close-low)-(high-close))/spread
        money_flow = multiplier*volume
        return money_flow.rolling(period).sum()/volume.rolling(period).sum().replace(0, np.nan)

    def _force_index(self, close, volume, period=13):
        return (close.diff()*volume).ewm(span=period, adjust=False, min_periods=period).mean()

    def _pivot_points(self, high, low, close):
        if len(high) < 2:
            return None
        ph, pl, pc = float(high.iloc[-2]), float(low.iloc[-2]), float(close.iloc[-2])
        pivot = (ph+pl+pc)/3
        return {"pivot":pivot,"r1":2*pivot-pl,"s1":2*pivot-ph,
                "r2":pivot+(ph-pl),"s2":pivot-(ph-pl),
                "r3":ph+2*(pivot-pl),"s3":pl-2*(ph-pivot)}

    def _fibonacci_retracements(self, high, low):
        if high.empty:
            return None
        top, bottom = float(high.max()), float(low.min())
        diff = top-bottom
        return {"0.0":top,"0.236":top-.236*diff,"0.382":top-.382*diff,
                "0.5":top-.5*diff,"0.618":top-.618*diff,"0.786":top-.786*diff,"1.0":bottom}


def compute_indicators(df: pd.DataFrame) -> Dict[str, IndicatorResult]:
    return TechnicalIndicators().compute_all(df)


def dataframe_from_candles(candles: List[Dict]) -> pd.DataFrame:
    df = pd.DataFrame(candles)
    if df.empty:
        return df
    if "time" in df.columns:
        # Support both Unix seconds and already-parsed timestamps.
        if pd.api.types.is_numeric_dtype(df["time"]):
            df["time"] = pd.to_datetime(df["time"], unit="s", errors="coerce")
        else:
            df["time"] = pd.to_datetime(df["time"], errors="coerce")
        df = df.dropna(subset=["time"]).set_index("time")
    return df
