"""
Technical Analysis Indicators
Using pandas-ta for 100+ indicators + custom implementations
"""
import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass
from enum import Enum

# Try to import pandas-ta
try:
    import pandas_ta as ta
    HAS_PANDAS_TA = True
except ImportError:
    HAS_PANDAS_TA = False
    print("Warning: pandas-ta not installed. Using fallback implementations.")

# Try to import TA-Lib
try:
    import talib
    HAS_TALIB = True
except ImportError:
    HAS_TALIB = False
    print("Warning: TA-Lib not installed. Using fallback implementations.")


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


class TechnicalIndicators:
    """Comprehensive technical analysis indicators"""
    
    def __init__(self):
        self._cache: Dict[str, pd.DataFrame] = {}
    
    def compute_all(self, df: pd.DataFrame) -> Dict[str, IndicatorResult]:
        """Compute all major indicators"""
        results = {}
        
        # Trend indicators
        results.update(self._compute_trend_indicators(df))
        
        # Momentum indicators
        results.update(self._compute_momentum_indicators(df))
        
        # Volatility indicators
        results.update(self._compute_volatility_indicators(df))
        
        # Volume indicators
        results.update(self._compute_volume_indicators(df))
        
        # Support/Resistance
        results.update(self._compute_support_resistance(df))
        
        return results
    
    def _compute_trend_indicators(self, df: pd.DataFrame) -> Dict[str, IndicatorResult]:
        """Compute trend-following indicators"""
        results = {}
        close = df['close']
        high = df['high']
        low = df['low']
        
        # Moving Averages. A series can be non-empty while its latest value
        # is NaN (for example, SMA_200 with fewer than 200 candles).
        for period in [5, 9, 10, 20, 21, 50, 100, 200]:
            sma = self._sma(close, period)
            ema = self._ema(close, period)

            sma_value = sma.iloc[-1] if isinstance(sma, pd.Series) and not sma.empty else None
            ema_value = ema.iloc[-1] if isinstance(ema, pd.Series) and not ema.empty else None

            if sma_value is not None and not pd.notna(sma_value):
                sma_value = None
            if ema_value is not None and not pd.notna(ema_value):
                ema_value = None

            results[f'SMA_{period}'] = IndicatorResult(
                f'SMA_{period}',
                float(sma_value) if sma_value is not None else None,
                self._ma_signal(float(close.iloc[-1]), float(sma_value))
                if sma_value is not None else TrendDirection.NEUTRAL
            )
            results[f'EMA_{period}'] = IndicatorResult(
                f'EMA_{period}',
                float(ema_value) if ema_value is not None else None,
                self._ma_signal(float(close.iloc[-1]), float(ema_value))
                if ema_value is not None else TrendDirection.NEUTRAL
            )
        
        # EMA Crossovers
        ema_fast = self._ema(close, 9)
        ema_slow = self._ema(close, 21)
        if not ema_fast.empty and not ema_slow.empty:
            results['EMA_9_21_CROSS'] = IndicatorResult(
                'EMA_9_21_CROSS',
                {'fast': ema_fast.iloc[-1], 'slow': ema_slow.iloc[-1]},
                TrendDirection.BULLISH if ema_fast.iloc[-1] > ema_slow.iloc[-1] else TrendDirection.BEARISH,
                {'crossover': self._detect_crossover(ema_fast, ema_slow)}
            )
        
        # MACD
        macd_data = self._macd(close)
        if macd_data:
            results['MACD'] = IndicatorResult(
                'MACD', macd_data,
                TrendDirection.BULLISH if macd_data['macd'] > macd_data['signal'] else TrendDirection.BEARISH
            )
        
        # ADX
        adx_data = self._adx(high, low, close)
        if adx_data:
            results['ADX'] = IndicatorResult(
                'ADX', adx_data,
                TrendDirection.BULLISH if adx_data['adx'] > 25 and adx_data['plus_di'] > adx_data['minus_di']
                else TrendDirection.BEARISH if adx_data['adx'] > 25 and adx_data['minus_di'] > adx_data['plus_di']
                else TrendDirection.NEUTRAL
            )
        
        # SuperTrend
        st_data = self._supertrend(high, low, close)
        if st_data:
            results['SUPERTREND'] = IndicatorResult(
                'SUPERTREND', st_data,
                TrendDirection.BULLISH if st_data['trend'] == 'up' else TrendDirection.BEARISH
            )
        
        # Ichimoku
        ichi_data = self._ichimoku(high, low, close)
        if ichi_data:
            results['ICHIMOKU'] = IndicatorResult(
                'ICHIMOKU', ichi_data,
                TrendDirection.BULLISH if ichi_data['price_above_cloud'] else TrendDirection.BEARISH
            )
        
        # Parabolic SAR
        psar = self._psar(high, low, close)
        if isinstance(psar, pd.DataFrame):
            psar = psar.bfill(axis=1).iloc[:, 0] if not psar.empty else pd.Series(dtype=float)
        if isinstance(psar, pd.Series) and not psar.dropna().empty:
            psar_value = float(psar.dropna().iloc[-1])
            results['PSAR'] = IndicatorResult(
                'PSAR', psar_value,
                TrendDirection.BULLISH if float(close.iloc[-1]) > psar_value else TrendDirection.BEARISH
            )
        
        return results
    
    def _compute_momentum_indicators(self, df: pd.DataFrame) -> Dict[str, IndicatorResult]:
        """Compute momentum oscillators"""
        results = {}
        close = df['close']
        high = df['high']
        low = df['low']
        
        # RSI
        rsi = self._rsi(close, 14)
        if not rsi.empty:
            val = rsi.iloc[-1]
            results['RSI_14'] = IndicatorResult(
                'RSI_14', val,
                TrendDirection.BULLISH if val < 30 else TrendDirection.BEARISH if val > 70 else TrendDirection.NEUTRAL,
                {'oversold': val < 30, 'overbought': val > 70}
            )
        
        # Stochastic
        stoch = self._stochastic(high, low, close)
        if stoch:
            results['STOCHASTIC'] = IndicatorResult(
                'STOCHASTIC', stoch,
                TrendDirection.BULLISH if stoch['k'] < 20 else TrendDirection.BEARISH if stoch['k'] > 80 else TrendDirection.NEUTRAL
            )
        
        # Williams %R
        willr = self._williams_r(high, low, close)
        if not willr.empty:
            val = willr.iloc[-1]
            results['WILLIAMS_R'] = IndicatorResult(
                'WILLIAMS_R', val,
                TrendDirection.BULLISH if val < -80 else TrendDirection.BEARISH if val > -20 else TrendDirection.NEUTRAL
            )
        
        # CCI
        cci = self._cci(high, low, close)
        if not cci.empty:
            val = cci.iloc[-1]
            results['CCI'] = IndicatorResult(
                'CCI', val,
                TrendDirection.BULLISH if val < -100 else TrendDirection.BEARISH if val > 100 else TrendDirection.NEUTRAL
            )
        
        # MFI
        mfi = self._mfi(high, low, close, df['volume'])
        if not mfi.empty:
            val = mfi.iloc[-1]
            results['MFI'] = IndicatorResult(
                'MFI', val,
                TrendDirection.BULLISH if val < 20 else TrendDirection.BEARISH if val > 80 else TrendDirection.NEUTRAL
            )
        
        # Rate of Change
        roc = self._roc(close, 10)
        if not roc.empty:
            val = roc.iloc[-1]
            results['ROC_10'] = IndicatorResult(
                'ROC_10', val,
                TrendDirection.BULLISH if val > 0 else TrendDirection.BEARISH
            )
        
        # Momentum
        mom = self._momentum(close, 10)
        if not mom.empty:
            val = mom.iloc[-1]
            results['MOMENTUM_10'] = IndicatorResult(
                'MOMENTUM_10', val,
                TrendDirection.BULLISH if val > 0 else TrendDirection.BEARISH
            )
        
        return results
    
    def _compute_volatility_indicators(self, df: pd.DataFrame) -> Dict[str, IndicatorResult]:
        """Compute volatility indicators"""
        results = {}
        close = df['close']
        high = df['high']
        low = df['low']
        
        # Bollinger Bands
        bb = self._bollinger_bands(close, 20, 2)
        if bb:
            results['BOLLINGER_BANDS'] = IndicatorResult(
                'BOLLINGER_BANDS', bb,
                TrendDirection.BULLISH if close.iloc[-1] < bb['lower'] else 
                TrendDirection.BEARISH if close.iloc[-1] > bb['upper'] else TrendDirection.NEUTRAL,
                {'squeeze': bb['bandwidth'] < 0.1, 'position': bb['percent_b']}
            )
        
        # Keltner Channels
        kc = self._keltner_channels(high, low, close)
        if kc:
            results['KELTNER_CHANNELS'] = IndicatorResult(
                'KELTNER_CHANNELS', kc,
                TrendDirection.BULLISH if close.iloc[-1] < kc['lower'] else 
                TrendDirection.BEARISH if close.iloc[-1] > kc['upper'] else TrendDirection.NEUTRAL
            )
        
        # Donchian Channels
        dc = self._donchian_channels(high, low, 20)
        if dc:
            results['DONCHIAN_CHANNELS'] = IndicatorResult(
                'DONCHIAN_CHANNELS', dc,
                TrendDirection.BULLISH if close.iloc[-1] >= dc['upper'] else 
                TrendDirection.BEARISH if close.iloc[-1] <= dc['lower'] else TrendDirection.NEUTRAL
            )
        
        # ATR
        atr = self._atr(high, low, close, 14)
        if not atr.empty:
            results['ATR_14'] = IndicatorResult(
                'ATR_14', atr.iloc[-1],
                metadata={'atr_pct': atr.iloc[-1] / close.iloc[-1] * 100}
            )
        
        # Standard Deviation
        std = self._stddev(close, 20)
        if not std.empty:
            results['STDDEV_20'] = IndicatorResult(
                'STDDEV_20', std.iloc[-1]
            )
        
        return results
    
    def _compute_volume_indicators(self, df: pd.DataFrame) -> Dict[str, IndicatorResult]:
        """Compute volume-based indicators"""
        results = {}
        close = df['close']
        high = df['high']
        low = df['low']
        volume = df['volume']
        
        # OBV
        obv = self._obv(close, volume)
        if not obv.empty:
            results['OBV'] = IndicatorResult(
                'OBV', obv.iloc[-1],
                TrendDirection.BULLISH if obv.iloc[-1] > obv.iloc[-2] else TrendDirection.BEARISH
            )
        
        # VWAP
        vwap = self._vwap(high, low, close, volume)
        if not vwap.empty:
            results['VWAP'] = IndicatorResult(
                'VWAP', vwap.iloc[-1],
                TrendDirection.BULLISH if close.iloc[-1] > vwap.iloc[-1] else TrendDirection.BEARISH
            )
        
        # Volume SMA
        vol_sma = self._sma(volume, 20)
        if not vol_sma.empty:
            results['VOLUME_SMA_20'] = IndicatorResult(
                'VOLUME_SMA_20', vol_sma.iloc[-1],
                metadata={'volume_ratio': volume.iloc[-1] / vol_sma.iloc[-1] if vol_sma.iloc[-1] > 0 else 0}
            )
        
        # CMF (Chaikin Money Flow)
        cmf = self._cmf(high, low, close, volume, 20)
        if not cmf.empty:
            val = cmf.iloc[-1]
            results['CMF'] = IndicatorResult(
                'CMF', val,
                TrendDirection.BULLISH if val > 0.1 else TrendDirection.BEARISH if val < -0.1 else TrendDirection.NEUTRAL
            )
        
        # Force Index
        fi = self._force_index(close, volume, 13)
        if not fi.empty:
            results['FORCE_INDEX'] = IndicatorResult(
                'FORCE_INDEX', fi.iloc[-1],
                TrendDirection.BULLISH if fi.iloc[-1] > 0 else TrendDirection.BEARISH
            )
        
        return results
    
    def _compute_support_resistance(self, df: pd.DataFrame) -> Dict[str, IndicatorResult]:
        """Compute support/resistance levels"""
        results = {}
        close = df['close']
        high = df['high']
        low = df['low']
        
        # Pivot Points
        pivot = self._pivot_points(high, low, close)
        if pivot:
            results['PIVOT_POINTS'] = IndicatorResult(
                'PIVOT_POINTS', pivot,
                metadata={'current_price': close.iloc[-1]}
            )
        
        # Fibonacci Retracements
        fib = self._fibonacci_retracements(high, low)
        if fib:
            results['FIBONACCI'] = IndicatorResult(
                'FIBONACCI', fib,
                metadata={'current_price': close.iloc[-1]}
            )
        
        # Recent High/Low
        lookback = min(20, len(df))
        recent_high = high.tail(lookback).max()
        recent_low = low.tail(lookback).min()
        
        results['RECENT_HIGH_20'] = IndicatorResult('RECENT_HIGH_20', recent_high)
        results['RECENT_LOW_20'] = IndicatorResult('RECENT_LOW_20', recent_low)
        
        return results
    
    # ==================== Core Indicator Implementations ====================
    
    def _sma(self, series: pd.Series, period: int) -> pd.Series:
        """Calculate SMA and fall back safely when pandas-ta cannot produce one."""
        if HAS_PANDAS_TA:
            try:
                result = ta.sma(series, length=period)
                if isinstance(result, pd.Series):
                    return result
            except Exception:
                # Keep the indicator engine operational if the optional library
                # rejects an input or period.
                pass

        return series.rolling(window=period, min_periods=period).mean()
    
    def _ema(self, series: pd.Series, period: int) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.ema(series, length=period)
        return series.ewm(span=period, adjust=False).mean()
    
    def _rsi(self, series: pd.Series, period: int = 14) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.rsi(series, length=period)
        if HAS_TALIB:
            return pd.Series(talib.RSI(series.values, timeperiod=period), index=series.index)
        
        delta = series.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
        rs = gain / loss
        return 100 - (100 / (1 + rs))
    
    def _macd(self, series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> Optional[Dict]:
        if HAS_PANDAS_TA:
            macd_df = ta.macd(series, fast=fast, slow=slow, signal=signal)
            if macd_df is not None and not macd_df.empty:
                last = macd_df.iloc[-1]
                return {
                    'macd': last[f'MACD_{fast}_{slow}_{signal}'],
                    'signal': last[f'MACDs_{fast}_{slow}_{signal}'],
                    'histogram': last[f'MACDh_{fast}_{slow}_{signal}']
                }
        if HAS_TALIB:
            macd, signal_line, hist = talib.MACD(series.values, fastperiod=fast, slowperiod=slow, signalperiod=signal)
            return {'macd': macd[-1], 'signal': signal_line[-1], 'histogram': hist[-1]}
        
        ema_fast = self._ema(series, fast)
        ema_slow = self._ema(series, slow)
        macd_line = ema_fast - ema_slow
        signal_line = self._ema(macd_line, signal)
        histogram = macd_line - signal_line
        
        return {
            'macd': macd_line.iloc[-1],
            'signal': signal_line.iloc[-1],
            'histogram': histogram.iloc[-1]
        }
    
    def _adx(self, high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> Optional[Dict]:
        if HAS_PANDAS_TA:
            adx_df = ta.adx(high, low, close, length=period)
            if adx_df is not None and not adx_df.empty:
                last = adx_df.iloc[-1]
                return {
                    'adx': last[f'ADX_{period}'],
                    'plus_di': last[f'DMP_{period}'],
                    'minus_di': last[f'DMN_{period}']
                }
        if HAS_TALIB:
            adx = talib.ADX(high.values, low.values, close.values, timeperiod=period)
            plus_di = talib.PLUS_DI(high.values, low.values, close.values, timeperiod=period)
            minus_di = talib.MINUS_DI(high.values, low.values, close.values, timeperiod=period)
            return {'adx': adx[-1], 'plus_di': plus_di[-1], 'minus_di': minus_di[-1]}
        return None
    
    def _supertrend(self, high: pd.Series, low: pd.Series, close: pd.Series, 
                    period: int = 10, multiplier: float = 3.0) -> Optional[Dict]:
        if HAS_PANDAS_TA:
            st_df = ta.supertrend(high, low, close, length=period, multiplier=multiplier)
            if st_df is not None and not st_df.empty:
                last = st_df.iloc[-1]
                return {
                    'value': last[f'SUPERT_{period}_{multiplier}'],
                    'trend': 'up' if last[f'SUPERTd_{period}_{multiplier}'] == 1 else 'down'
                }
        
        # Fallback implementation
        atr = self._atr(high, low, close, period)
        hl2 = (high + low) / 2
        upper = hl2 + multiplier * atr
        lower = hl2 - multiplier * atr
        
        trend = pd.Series(1, index=close.index)  # 1 = up, -1 = down
        supertrend = pd.Series(index=close.index)
        
        for i in range(1, len(close)):
            if close.iloc[i] > upper.iloc[i-1]:
                trend.iloc[i] = 1
            elif close.iloc[i] < lower.iloc[i-1]:
                trend.iloc[i] = -1
            else:
                trend.iloc[i] = trend.iloc[i-1]
                if trend.iloc[i] == 1 and lower.iloc[i] < lower.iloc[i-1]:
                    lower.iloc[i] = lower.iloc[i-1]
                if trend.iloc[i] == -1 and upper.iloc[i] > upper.iloc[i-1]:
                    upper.iloc[i] = upper.iloc[i-1]
            
            supertrend.iloc[i] = lower.iloc[i] if trend.iloc[i] == 1 else upper.iloc[i]
        
        return {
            'value': supertrend.iloc[-1],
            'trend': 'up' if trend.iloc[-1] == 1 else 'down'
        }
    
    def _ichimoku(self, high: pd.Series, low: pd.Series, close: pd.Series) -> Optional[Dict]:
        """Calculate Ichimoku values without relying on version-specific column names."""
        if not HAS_PANDAS_TA:
            return None

        try:
            ichi_result = ta.ichimoku(high, low, close)
            if not ichi_result or len(ichi_result) < 1:
                return None

            ichi_df = ichi_result[0]
            if ichi_df is None or ichi_df.empty:
                return None

            # pandas-ta versions use names such as ISA_9 or ISA_9_26.
            # Resolve by prefix instead of assuming one exact naming scheme.
            def column_value(prefix: str):
                matches = [column for column in ichi_df.columns if str(column).startswith(prefix)]
                if not matches:
                    return None
                values = ichi_df[matches[0]].dropna()
                return float(values.iloc[-1]) if not values.empty else None

            tenkan = column_value('ITS_')
            kijun = column_value('IKS_')
            senkou_a = column_value('ISA_')
            senkou_b = column_value('ISB_')
            chikou = column_value('ICS_')

            # Cloud comparison is only meaningful when both spans are available.
            cloud_values = [value for value in (senkou_a, senkou_b) if value is not None]
            if not cloud_values:
                return None

            return {
                'tenkan': tenkan,
                'kijun': kijun,
                'senkou_a': senkou_a,
                'senkou_b': senkou_b,
                'chikou': chikou,
                'price_above_cloud': float(close.iloc[-1]) > max(cloud_values)
            }
        except (KeyError, IndexError, TypeError, ValueError):
            # Ichimoku is optional; unavailable columns/data must not break
            # the complete technical-indicator endpoint.
            return None
    
    def _psar(self, high: pd.Series, low: pd.Series, close: pd.Series,
              af: float = 0.02, max_af: float = 0.2) -> pd.Series:
        """Return one PSAR value per candle across pandas-ta output variants."""
        if HAS_PANDAS_TA:
            try:
                result = ta.psar(high, low, close, af=af, max_af=max_af)
                if isinstance(result, pd.DataFrame) and not result.empty:
                    # pandas-ta returns separate long and short PSAR columns.
                    # Exactly one side is populated for each candle.
                    psar_columns = [
                        column for column in result.columns
                        if str(column).startswith(("PSARl_", "PSARs_"))
                    ]
                    if psar_columns:
                        return result[psar_columns].bfill(axis=1).iloc[:, 0]
                    numeric = result.select_dtypes(include="number")
                    if not numeric.empty:
                        return numeric.bfill(axis=1).iloc[:, 0]
                elif isinstance(result, pd.Series):
                    return result
            except (TypeError, ValueError, KeyError):
                pass
        if HAS_TALIB:
            return pd.Series(
                talib.SAR(high.values, low.values, acceleration=af, maximum=max_af),
                index=close.index
            )
        return pd.Series(index=close.index, dtype=float)
    
    def _stochastic(self, high: pd.Series, low: pd.Series, close: pd.Series, 
                    k_period: int = 14, d_period: int = 3) -> Optional[Dict]:
        if HAS_PANDAS_TA:
            stoch_df = ta.stoch(high, low, close, k=k_period, d=d_period)
            if stoch_df is not None and not stoch_df.empty:
                last = stoch_df.iloc[-1]
                return {'k': last[f'STOCHk_{k_period}_{d_period}'], 'd': last[f'STOCHd_{k_period}_{d_period}']}
        if HAS_TALIB:
            k, d = talib.STOCH(high.values, low.values, close.values, 
                               fastk_period=k_period, slowk_period=d_period, slowd_period=d_period)
            return {'k': k[-1], 'd': d[-1]}
        
        lowest_low = low.rolling(window=k_period).min()
        highest_high = high.rolling(window=k_period).max()
        k = 100 * (close - lowest_low) / (highest_high - lowest_low)
        d = k.rolling(window=d_period).mean()
        return {'k': k.iloc[-1], 'd': d.iloc[-1]}
    
    def _williams_r(self, high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.willr(high, low, close, length=period)
        if HAS_TALIB:
            return pd.Series(talib.WILLR(high.values, low.values, close.values, timeperiod=period), index=close.index)
        
        highest_high = high.rolling(window=period).max()
        lowest_low = low.rolling(window=period).min()
        return -100 * (highest_high - close) / (highest_high - lowest_low)
    
    def _cci(self, high: pd.Series, low: pd.Series, close: pd.Series, period: int = 20) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.cci(high, low, close, length=period)
        if HAS_TALIB:
            return pd.Series(talib.CCI(high.values, low.values, close.values, timeperiod=period), index=close.index)
        
        tp = (high + low + close) / 3
        sma_tp = tp.rolling(window=period).mean()
        mad = tp.rolling(window=period).apply(lambda x: np.mean(np.abs(x - np.mean(x))))
        return (tp - sma_tp) / (0.015 * mad)
    
    def _mfi(self, high: pd.Series, low: pd.Series, close: pd.Series, volume: pd.Series, period: int = 14) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.mfi(high, low, close, volume, length=period)
        if HAS_TALIB:
            return pd.Series(talib.MFI(high.values, low.values, close.values, volume.values, timeperiod=period), index=close.index)
        
        tp = (high + low + close) / 3
        mf = tp * volume
        pos_mf = mf.where(tp > tp.shift(1), 0).rolling(window=period).sum()
        neg_mf = mf.where(tp < tp.shift(1), 0).rolling(window=period).sum()
        mfr = pos_mf / neg_mf
        return 100 - (100 / (1 + mfr))
    
    def _roc(self, series: pd.Series, period: int = 10) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.roc(series, length=period)
        if HAS_TALIB:
            return pd.Series(talib.ROC(series.values, timeperiod=period), index=series.index)
        return ((series - series.shift(period)) / series.shift(period)) * 100
    
    def _momentum(self, series: pd.Series, period: int = 10) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.mom(series, length=period)
        if HAS_TALIB:
            return pd.Series(talib.MOM(series.values, timeperiod=period), index=series.index)
        return series - series.shift(period)
    
    def _bollinger_bands(self, series: pd.Series, period: int = 20, std_dev: float = 2) -> Optional[Dict]:
        if HAS_PANDAS_TA:
            bb_df = ta.bbands(series, length=period, std=std_dev)
            if bb_df is not None and not bb_df.empty:
                last = bb_df.iloc[-1]
                return {
                    'upper': last[f'BBU_{period}_{std_dev}'],
                    'middle': last[f'BBM_{period}_{std_dev}'],
                    'lower': last[f'BBL_{period}_{std_dev}'],
                    'bandwidth': last[f'BBB_{period}_{std_dev}'],
                    'percent_b': last[f'BBP_{period}_{std_dev}']
                }
        if HAS_TALIB:
            upper, middle, lower = talib.BBANDS(series.values, timeperiod=period, nbdevup=std_dev, nbdevdn=std_dev)
            bandwidth = (upper - lower) / middle
            percent_b = (series.values[-1] - lower[-1]) / (upper[-1] - lower[-1])
            return {'upper': upper[-1], 'middle': middle[-1], 'lower': lower[-1], 
                    'bandwidth': bandwidth[-1], 'percent_b': percent_b}
        
        sma = series.rolling(window=period).mean()
        std = series.rolling(window=period).std()
        upper = sma + std_dev * std
        lower = sma - std_dev * std
        bandwidth = (upper - lower) / sma
        percent_b = (series - lower) / (upper - lower)
        
        return {
            'upper': upper.iloc[-1], 'middle': sma.iloc[-1], 'lower': lower.iloc[-1],
            'bandwidth': bandwidth.iloc[-1], 'percent_b': percent_b.iloc[-1]
        }
    
    def _keltner_channels(self, high: pd.Series, low: pd.Series, close: pd.Series, 
                          period: int = 20, multiplier: float = 2) -> Optional[Dict]:
        if HAS_PANDAS_TA:
            kc_df = ta.kc(high, low, close, length=period, scalar=multiplier)
            if kc_df is not None and not kc_df.empty:
                last = kc_df.iloc[-1]
                return {
                    'upper': last[f'KCU_{period}_{multiplier}'],
                    'middle': last[f'KCM_{period}_{multiplier}'],
                    'lower': last[f'KCL_{period}_{multiplier}']
                }
        
        ema = self._ema(close, period)
        atr = self._atr(high, low, close, period)
        upper = ema + multiplier * atr
        lower = ema - multiplier * atr
        
        return {'upper': upper.iloc[-1], 'middle': ema.iloc[-1], 'lower': lower.iloc[-1]}
    
    def _donchian_channels(self, high: pd.Series, low: pd.Series, period: int = 20) -> Optional[Dict]:
        if HAS_PANDAS_TA:
            dc_df = ta.donchian(high, low, lower_length=period, upper_length=period)
            if dc_df is not None and not dc_df.empty:
                last = dc_df.iloc[-1]
                return {
                    'upper': last[f'DCU_{period}_{period}'],
                    'middle': last[f'DCM_{period}_{period}'],
                    'lower': last[f'DCL_{period}_{period}']
                }
        
        upper = high.rolling(window=period).max()
        lower = low.rolling(window=period).min()
        middle = (upper + lower) / 2
        
        return {'upper': upper.iloc[-1], 'middle': middle.iloc[-1], 'lower': lower.iloc[-1]}
    
    def _atr(self, high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.atr(high, low, close, length=period)
        if HAS_TALIB:
            return pd.Series(talib.ATR(high.values, low.values, close.values, timeperiod=period), index=close.index)
        
        tr1 = high - low
        tr2 = (high - close.shift(1)).abs()
        tr3 = (low - close.shift(1)).abs()
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
        return tr.rolling(window=period).mean()
    
    def _stddev(self, series: pd.Series, period: int = 20) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.stdev(series, length=period)
        return series.rolling(window=period).std()
    
    def _obv(self, close: pd.Series, volume: pd.Series) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.obv(close, volume)
        if HAS_TALIB:
            return pd.Series(talib.OBV(close.values, volume.values), index=close.index)
        
        obv = pd.Series(index=close.index, dtype=float)
        obv.iloc[0] = volume.iloc[0]
        for i in range(1, len(close)):
            if close.iloc[i] > close.iloc[i-1]:
                obv.iloc[i] = obv.iloc[i-1] + volume.iloc[i]
            elif close.iloc[i] < close.iloc[i-1]:
                obv.iloc[i] = obv.iloc[i-1] - volume.iloc[i]
            else:
                obv.iloc[i] = obv.iloc[i-1]
        return obv
    
    def _vwap(self, high: pd.Series, low: pd.Series, close: pd.Series, volume: pd.Series) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.vwap(high, low, close, volume)
        
        typical_price = (high + low + close) / 3
        cum_vol_price = (typical_price * volume).cumsum()
        cum_vol = volume.cumsum()
        return cum_vol_price / cum_vol
    
    def _cmf(self, high: pd.Series, low: pd.Series, close: pd.Series, volume: pd.Series, period: int = 20) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.cmf(high, low, close, volume, length=period)
        
        mfm = ((close - low) - (high - close)) / (high - low)
        mfv = mfm * volume
        return mfv.rolling(window=period).sum() / volume.rolling(window=period).sum()
    
    def _force_index(self, close: pd.Series, volume: pd.Series, period: int = 13) -> pd.Series:
        if HAS_PANDAS_TA:
            return ta.force_index(close, volume, length=period)
        
        fi = (close - close.shift(1)) * volume
        return fi.ewm(span=period).mean()
    
    def _pivot_points(self, high: pd.Series, low: pd.Series, close: pd.Series) -> Optional[Dict]:
        if len(high) < 2:
            return None
        
        prev_high = high.iloc[-2]
        prev_low = low.iloc[-2]
        prev_close = close.iloc[-2]
        
        pivot = (prev_high + prev_low + prev_close) / 3
        r1 = 2 * pivot - prev_low
        s1 = 2 * pivot - prev_high
        r2 = pivot + (prev_high - prev_low)
        s2 = pivot - (prev_high - prev_low)
        r3 = prev_high + 2 * (pivot - prev_low)
        s3 = prev_low - 2 * (prev_high - pivot)
        
        return {
            'pivot': pivot, 'r1': r1, 's1': s1, 'r2': r2, 's2': s2, 'r3': r3, 's3': s3
        }
    
    def _fibonacci_retracements(self, high: pd.Series, low: pd.Series) -> Optional[Dict]:
        if len(high) == 0:
            return None
        
        highest = high.max()
        lowest = low.min()
        diff = highest - lowest
        
        levels = {
            '0.0': highest,
            '0.236': highest - 0.236 * diff,
            '0.382': highest - 0.382 * diff,
            '0.5': highest - 0.5 * diff,
            '0.618': highest - 0.618 * diff,
            '0.786': highest - 0.786 * diff,
            '1.0': lowest
        }
        
        return levels
    
    def _ma_signal(self, price: float, ma: float) -> TrendDirection:
        if price > ma:
            return TrendDirection.BULLISH
        elif price < ma:
            return TrendDirection.BEARISH
        return TrendDirection.NEUTRAL
    
    def _detect_crossover(self, fast: pd.Series, slow: pd.Series) -> str:
        if len(fast) < 2 or len(slow) < 2:
            return 'none'
        if fast.iloc[-2] <= slow.iloc[-2] and fast.iloc[-1] > slow.iloc[-1]:
            return 'bullish_cross'
        elif fast.iloc[-2] >= slow.iloc[-2] and fast.iloc[-1] < slow.iloc[-1]:
            return 'bearish_cross'
        return 'none'


# Convenience function
def compute_indicators(df: pd.DataFrame) -> Dict[str, IndicatorResult]:
    """Compute all indicators for a DataFrame"""
    indicators = TechnicalIndicators()
    return indicators.compute_all(df)


def dataframe_from_candles(candles: List[Dict]) -> pd.DataFrame:
    """Convert candle list to DataFrame"""
    df = pd.DataFrame(candles)
    if 'time' in df.columns:
        df['time'] = pd.to_datetime(df['time'], unit='s')
        df.set_index('time', inplace=True)
    return df