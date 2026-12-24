"""
VWAP Reclaim Strategy
Intraday mean reversion to VWAP
"""
import logging
from typing import Dict, List, Optional
from ..base import BaseStrategy, StrategySignal, SignalAction, StrategyConfig, TechnicalStrategy

logger = logging.getLogger(__name__)


class VWAPReclaimStrategy(TechnicalStrategy):
    """Price reclaims VWAP with volume confirmation"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.volume_threshold = config.parameters.get('volume_threshold', 1.5)
        self.max_deviation = config.parameters.get('max_deviation', 0.02)  # 2% from VWAP
        self.require_vwap_slope = config.parameters.get('require_vwap_slope', True)
        self.min_candles_since_open = config.parameters.get('min_candles_since_open', 5)
        
        self.required_indicators = [
            'VWAP',
            'VOLUME_SMA_20'
        ]
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate VWAP Reclaim strategy"""
        
        # Only for intraday timeframes
        if timeframe not in ['1minute', '3minute', '5minute', '15minute', '30minute']:
            return None
        
        if len(candles) < self.min_candles_since_open:
            return None
        
        vwap = indicators.get('VWAP')
        vol_sma = indicators.get('VOLUME_SMA_20')
        
        if not vwap or not vol_sma:
            return None
        
        vwap_val = vwap[-1] if hasattr(vwap, '__len__') else vwap
        vwap_slope = self._calc_slope(vwap) if hasattr(vwap, '__len__') and len(vwap) > 5 else 0
        
        curr_volume = candles[-1]['volume']
        avg_volume = vol_sma[-1] if hasattr(vol_sma, '__len__') and vol_sma else curr_volume
        
        price = candles[-1]['close']
        prev_close = candles[-2]['close'] if len(candles) > 1 else price
        open_price = candles[0]['open']  # Day open
        
        # Deviation from VWAP
        deviation = (price - vwap_val) / vwap_val
        prev_deviation = (prev_close - vwap_val) / vwap_val
        
        volume_ok = curr_volume > avg_volume * self.volume_threshold
        
        # BUY: Price was below VWAP, now reclaims it
        was_below = prev_deviation < -0.002  # Was below VWAP
        now_above = deviation > 0.001  # Now above VWAP
        vwap_rising = vwap_slope > 0 if self.require_vwap_slope else True
        
        # SELL: Price was above VWAP, now breaks below
        was_above = prev_deviation > 0.002
        now_below = deviation < -0.001
        vwap_falling = vwap_slope < 0 if self.require_vwap_slope else True
        
        # Also check max deviation (don't chase extended moves)
        deviation_ok = abs(deviation) < self.max_deviation
        
        action = None
        reason = ""
        
        if was_below and now_above and vwap_rising and volume_ok and deviation_ok:
            action = SignalAction.BUY
            reason = f"Price reclaimed VWAP ({vwap_val:.2f}); Dev={deviation:.2%}; Vol ratio={curr_volume/avg_volume:.1f}"
        elif was_above and now_below and vwap_falling and volume_ok and deviation_ok:
            action = SignalAction.SELL
            reason = f"Price broke below VWAP ({vwap_val:.2f}); Dev={deviation:.2%}; Vol ratio={curr_volume/avg_volume:.1f}"
        
        if action:
            atr = indicators.get('ATR_14')
            atr_val = atr[-1] if hasattr(atr, '__len__') and atr else price * 0.015
            
            if action == SignalAction.BUY:
                stop_loss = vwap_val - atr_val
                target = price + 2 * (price - vwap_val)
            else:
                stop_loss = vwap_val + atr_val
                target = price - 2 * (vwap_val - price)
            
            return StrategySignal(
                action=action,
                symbol=symbol,
                timeframe=timeframe,
                price=price,
                confidence=0.75,
                reason=reason,
                metadata={
                    'vwap': vwap_val,
                    'deviation_pct': deviation * 100,
                    'vwap_slope': vwap_slope,
                    'volume_ratio': curr_volume / avg_volume if avg_volume > 0 else 1
                },
                stop_loss=round(stop_loss, 2),
                target=round(target, 2)
            )
        
        return None
    
    def _calc_slope(self, series) -> float:
        """Calculate slope of last 5 values"""
        if len(series) < 5:
            return 0
        vals = list(series[-5:])
        n = len(vals)
        x = list(range(n))
        x_mean = sum(x) / n
        y_mean = sum(vals) / n
        num = sum((x[i] - x_mean) * (vals[i] - y_mean) for i in range(n))
        den = sum((x[i] - x_mean) ** 2 for i in range(n))
        return num / den if den > 0 else 0


class AnchoredVWAPStrategy(TechnicalStrategy):
    """Anchored VWAP from significant points"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.anchor_type = config.parameters.get('anchor_type', 'high_volume')  # 'high_volume', 'gap', 'earnings'
        self.lookback_days = config.parameters.get('lookback_days', 20)
        
        self.required_indicators = ['VWAP', 'VOLUME_SMA_20']
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate Anchored VWAP strategy"""
        
        if len(candles) < 20:
            return None
        
        # Find anchor point
        anchor_idx = self._find_anchor(candles)
        if anchor_idx is None or anchor_idx >= len(candles) - 5:
            return None
        
        # Calculate anchored VWAP from anchor to current
        anchored_vwap = self._calc_anchored_vwap(candles[anchor_idx:])
        if anchored_vwap is None:
            return None
        
        price = candles[-1]['close']
        prev_close = candles[-2]['close']
        
        deviation = (price - anchored_vwap) / anchored_vwap
        prev_deviation = (prev_close - anchored_vwap) / anchored_vwap
        
        # BUY: Reclaim anchored VWAP
        buy_signal = prev_deviation < -0.005 and deviation > -0.001
        
        # SELL: Break anchored VWAP
        sell_signal = prev_deviation > 0.005 and deviation < 0.001
        
        action = None
        reason = ""
        
        if buy_signal:
            action = SignalAction.BUY
            reason = f"Reclaimed Anchored VWAP ({anchored_vwap:.2f}) from {candles[anchor_idx]['time']}"
        elif sell_signal:
            action = SignalAction.SELL
            reason = f"Broke Anchored VWAP ({anchored_vwap:.2f}) from {candles[anchor_idx]['time']}"
        
        if action:
            atr = indicators.get('ATR_14')
            atr_val = atr[-1] if hasattr(atr, '__len__') and atr else price * 0.02
            
            if action == SignalAction.BUY:
                stop_loss = anchored_vwap - atr_val
                target = price + 2 * (price - anchored_vwap)
            else:
                stop_loss = anchored_vwap + atr_val
                target = price - 2 * (anchored_vwap - price)
            
            return StrategySignal(
                action=action,
                symbol=symbol,
                timeframe=timeframe,
                price=price,
                confidence=0.7,
                reason=reason,
                metadata={
                    'anchored_vwap': anchored_vwap,
                    'anchor_idx': anchor_idx,
                    'deviation_pct': deviation * 100
                },
                stop_loss=round(stop_loss, 2),
                target=round(target, 2)
            )
        
        return None
    
    def _find_anchor(self, candles: List[Dict]) -> Optional[int]:
        """Find anchor candle index"""
        if self.anchor_type == 'high_volume':
            # Highest volume candle in lookback
            lookback = candles[-self.lookback_days:] if len(candles) > self.lookback_days else candles
            max_vol_idx = max(range(len(lookback)), key=lambda i: lookback[i]['volume'])
            return len(candles) - len(lookback) + max_vol_idx
        
        elif self.anchor_type == 'gap':
            # Gap up/down candle
            for i in range(1, len(candles)):
                gap = (candles[i]['open'] - candles[i-1]['close']) / candles[i-1]['close']
                if abs(gap) > 0.02:  # 2% gap
                    return i
        
        return None
    
    def _calc_anchored_vwap(self, candles: List[Dict]) -> Optional[float]:
        """Calculate VWAP from anchor"""
        if not candles:
            return None
        
        cum_pv = 0
        cum_vol = 0
        
        for c in candles:
            typical = (c['high'] + c['low'] + c['close']) / 3
            cum_pv += typical * c['volume']
            cum_vol += c['volume']
        
        return cum_pv / cum_vol if cum_vol > 0 else None