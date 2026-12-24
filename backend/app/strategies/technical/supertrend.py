"""
SuperTrend Strategy
Trend following with ATR-based trailing stops
"""
import logging
from typing import Dict, List, Optional
from ..base import BaseStrategy, StrategySignal, SignalAction, StrategyConfig, TechnicalStrategy

logger = logging.getLogger(__name__)


class SuperTrendStrategy(TechnicalStrategy):
    """SuperTrend trend following strategy"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.period = config.parameters.get('period', 10)
        self.multiplier = config.parameters.get('multiplier', 3.0)
        self.use_heikin_ashi = config.parameters.get('use_heikin_ashi', False)
        self.require_adx = config.parameters.get('require_adx', True)
        self.adx_threshold = config.parameters.get('adx_threshold', 20)
        
        self.required_indicators = [
            'SUPERTREND',
            'ADX_14'
        ]
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate SuperTrend strategy"""
        
        if len(candles) < self.period + 5:
            return None
        
        st = indicators.get('SUPERTREND')
        adx = indicators.get('ADX_14')
        
        if not st:
            return None
        
        # ST structure: {'value': , 'trend': 'up'/'down'}
        st_value = st.get('value')
        st_trend = st.get('trend')
        
        if st_value is None or st_trend is None:
            return None
        
        adx_val = adx[-1] if hasattr(adx, '__len__') and adx else (adx.get('adx') if isinstance(adx, dict) else 25)
        
        price = candles[-1]['close']
        prev_close = candles[-2]['close'] if len(candles) > 1 else price
        
        # ADX filter
        adx_ok = adx_val >= self.adx_threshold if self.require_adx else True
        
        # BUY: Trend flips to UP (price crosses above SuperTrend)
        trend_flip_up = st_trend == 'up'
        price_above_st = price > st_value
        prev_below_st = prev_close <= st_value
        
        # SELL: Trend flips to DOWN (price crosses below SuperTrend)
        trend_flip_down = st_trend == 'down'
        price_below_st = price < st_value
        prev_above_st = prev_close >= st_value
        
        action = None
        reason = ""
        
        if trend_flip_up and price_above_st and prev_below_st and adx_ok:
            action = SignalAction.BUY
            reason = f"SuperTrend flipped UP ({st_value:.2f}); ADX={adx_val:.1f}"
        elif trend_flip_down and price_below_st and prev_above_st and adx_ok:
            action = SignalAction.SELL
            reason = f"SuperTrend flipped DOWN ({st_value:.2f}); ADX={adx_val:.1f}"
        
        # Also allow trend continuation entries on pullbacks
        if not action and adx_ok:
            # Pullback to SuperTrend in uptrend
            if st_trend == 'up' and price_above_st:
                # Check if price pulled back near ST
                pullback_pct = (price - st_value) / price * 100
                if 0 < pullback_pct < 1.5:  # Within 1.5% of ST
                    # Check if previous candle was further away
                    prev_pullback = (prev_close - st_value) / prev_close * 100
                    if prev_pullback > pullback_pct:
                        action = SignalAction.BUY
                        reason = f"Pullback to SuperTrend in uptrend; ST={st_value:.2f}; ADX={adx_val:.1f}"
            
            # Pullback to SuperTrend in downtrend
            elif st_trend == 'down' and price_below_st:
                pullback_pct = (st_value - price) / price * 100
                if 0 < pullback_pct < 1.5:
                    prev_pullback = (st_value - prev_close) / prev_close * 100
                    if prev_pullback > pullback_pct:
                        action = SignalAction.SELL
                        reason = f"Pullback to SuperTrend in downtrend; ST={st_value:.2f}; ADX={adx_val:.1f}"
        
        if action:
            # SuperTrend value as trailing stop
            if action == SignalAction.BUY:
                stop_loss = st_value
                # Target: 2:1 or 3:1 risk-reward
                risk = price - stop_loss
                target = price + 2.5 * risk
            else:
                stop_loss = st_value
                risk = stop_loss - price
                target = price - 2.5 * risk
            
            return StrategySignal(
                action=action,
                symbol=symbol,
                timeframe=timeframe,
                price=price,
                confidence=0.8 if adx_val > 25 else 0.65,
                reason=reason,
                metadata={
                    'supertrend_value': st_value,
                    'supertrend_trend': st_trend,
                    'adx': adx_val
                },
                stop_loss=round(stop_loss, 2),
                target=round(target, 2)
            )
        
        return None


class SuperTrendMTFStrategy(TechnicalStrategy):
    """Multi-timeframe SuperTrend"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.period = config.parameters.get('period', 10)
        self.multiplier = config.parameters.get('multiplier', 3.0)
        self.higher_tf = config.parameters.get('higher_tf', '15minute')
        self.require_alignment = config.parameters.get('require_alignment', True)
        
        self.required_indicators = ['SUPERTREND']
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        mtf_data: Dict[str, Dict] = None,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate with higher timeframe alignment"""
        
        # Base signal
        base_strategy = SuperTrendStrategy(StrategyConfig(
            name='SuperTrend_Base',
            type=type('obj', (object,), {'value': 'technical'})(),
            symbols=[symbol],
            timeframes=[timeframe],
            parameters=self.config.parameters
        ))
        
        base_signal = base_strategy.evaluate(symbol, timeframe, candles, indicators)
        if not base_signal:
            return None
        
        # Check higher timeframe alignment
        if self.require_alignment and mtf_data:
            higher_st = mtf_data.get(self.higher_tf, {}).get('SUPERTREND')
            if higher_st:
                higher_trend = higher_st.get('trend')
                if base_signal.action == SignalAction.BUY and higher_trend != 'up':
                    return None
                if base_signal.action == SignalAction.SELL and higher_trend != 'down':
                    return None
                
                # Boost confidence if aligned
                base_signal.confidence = min(base_signal.confidence * 1.15, 0.95)
                base_signal.reason += f" (Aligned with {self.higher_tf})"
        
        return base_signal