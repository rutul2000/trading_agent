"""
Bollinger Bands Mean Reversion Strategy
"""
import logging
from typing import Dict, List, Optional
from ..base import BaseStrategy, StrategySignal, SignalAction, StrategyConfig, TechnicalStrategy

logger = logging.getLogger(__name__)


class BollingerMeanReversionStrategy(TechnicalStrategy):
    """Mean reversion using Bollinger Bands"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.period = config.parameters.get('period', 20)
        self.std_dev = config.parameters.get('std_dev', 2.0)
        self.rsi_filter = config.parameters.get('rsi_filter', True)
        self.rsi_period = config.parameters.get('rsi_period', 14)
        self.rsi_oversold = config.parameters.get('rsi_oversold', 30)
        self.rsi_overbought = config.parameters.get('rsi_overbought', 70)
        self.require_middle_cross = config.parameters.get('require_middle_cross', False)
        
        self.required_indicators = [
            'BOLLINGER_BANDS',
            f'RSI_{self.rsi_period}'
        ]
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate Bollinger Mean Reversion strategy"""
        
        if len(candles) < self.period + 5:
            return None
        
        bb = indicators.get('BOLLINGER_BANDS')
        rsi = indicators.get(f'RSI_{self.rsi_period}')
        
        if not bb or not rsi:
            return None
        
        # BB structure: {'upper': , 'middle': , 'lower': , 'bandwidth': , 'percent_b': }
        upper = bb.get('upper')
        middle = bb.get('middle')
        lower = bb.get('lower')
        percent_b = bb.get('percent_b', 0.5)
        
        curr_rsi = rsi[-1] if hasattr(rsi, '__len__') else rsi
        price = candles[-1]['close']
        prev_close = candles[-2]['close'] if len(candles) > 1 else price
        
        # BUY: Price at or below lower band + RSI oversold
        at_lower = price <= lower * 1.002  # Small buffer
        rsi_oversold = curr_rsi <= self.rsi_oversold if self.rsi_filter else True
        middle_cross_up = prev_close < middle and price > middle if self.require_middle_cross else True
        
        # SELL: Price at or above upper band + RSI overbought
        at_upper = price >= upper * 0.998
        rsi_overbought = curr_rsi >= self.rsi_overbought if self.rsi_filter else True
        middle_cross_down = prev_close > middle and price < middle if self.require_middle_cross else True
        
        action = None
        reason = ""
        
        if at_lower and rsi_oversold and middle_cross_up:
            action = SignalAction.BUY
            reason = f"Price at lower BB ({lower:.2f}); RSI={curr_rsi:.1f} oversold; %B={percent_b:.2f}"
        elif at_upper and rsi_overbought and middle_cross_down:
            action = SignalAction.SELL
            reason = f"Price at upper BB ({upper:.2f}); RSI={curr_rsi:.1f} overbought; %B={percent_b:.2f}"
        
        if action:
            # Stop/Target
            band_width = upper - lower
            atr = indicators.get('ATR_14')
            atr_val = atr[-1] if hasattr(atr, '__len__') and atr else price * 0.02
            
            if action == SignalAction.BUY:
                # Stop below lower band
                stop_loss = min(price - 1.5 * atr_val, lower - 0.5 * band_width)
                # Target at middle or upper
                target = middle
            else:
                stop_loss = max(price + 1.5 * atr_val, upper + 0.5 * band_width)
                target = middle
            
            return StrategySignal(
                action=action,
                symbol=symbol,
                timeframe=timeframe,
                price=price,
                confidence=0.7,
                reason=reason,
                metadata={
                    'upper_band': upper,
                    'middle_band': middle,
                    'lower_band': lower,
                    'percent_b': percent_b,
                    'rsi': curr_rsi
                },
                stop_loss=round(stop_loss, 2),
                target=round(target, 2)
            )
        
        return None


class BollingerBreakoutStrategy(TechnicalStrategy):
    """Bollinger Band Breakout (Squeeze)"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.period = config.parameters.get('period', 20)
        self.std_dev = config.parameters.get('std_dev', 2.0)
        self.squeeze_threshold = config.parameters.get('squeeze_threshold', 0.1)  # Bandwidth %
        self.volume_confirm = config.parameters.get('volume_confirm', True)
        self.volume_threshold = config.parameters.get('volume_threshold', 1.5)
        
        self.required_indicators = [
            'BOLLINGER_BANDS',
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
        """Evaluate Bollinger Breakout strategy"""
        
        if len(candles) < self.period + 10:
            return None
        
        bb = indicators.get('BOLLINGER_BANDS')
        vol_sma = indicators.get('VOLUME_SMA_20')
        
        if not bb or not vol_sma:
            return None
        
        upper = bb.get('upper')
        lower = bb.get('lower')
        middle = bb.get('middle')
        bandwidth = bb.get('bandwidth', 0)
        percent_b = bb.get('percent_b', 0.5)
        
        curr_volume = candles[-1]['volume']
        avg_volume = vol_sma[-1] if hasattr(vol_sma, '__len__') and vol_sma else curr_volume
        price = candles[-1]['close']
        prev_close = candles[-2]['close'] if len(candles) > 1 else price
        
        # Check for squeeze (low bandwidth)
        in_squeeze = bandwidth < self.squeeze_threshold
        
        # Breakout conditions
        volume_ok = curr_volume > avg_volume * self.volume_threshold if self.volume_confirm else True
        
        # BUY: Break above upper band after squeeze
        buy_breakout = prev_close <= upper and price > upper
        buy_squeeze = in_squeeze  # Was in squeeze before
        
        # SELL: Break below lower band after squeeze
        sell_breakout = prev_close >= lower and price < lower
        sell_squeeze = in_squeeze
        
        action = None
        reason = ""
        
        if buy_breakout and buy_squeeze and volume_ok:
            action = SignalAction.BUY
            reason = f"BB Breakout above upper band ({upper:.2f}); Squeeze={in_squeeze}; Vol ratio={curr_volume/avg_volume:.1f}"
        elif sell_breakout and sell_squeeze and volume_ok:
            action = SignalAction.SELL
            reason = f"BB Breakout below lower band ({lower:.2f}); Squeeze={in_squeeze}; Vol ratio={curr_volume/avg_volume:.1f}"
        
        if action:
            atr = indicators.get('ATR_14')
            atr_val = atr[-1] if hasattr(atr, '__len__') and atr else price * 0.02
            
            if action == SignalAction.BUY:
                stop_loss = middle  # Middle band as stop
                target = price + 2 * (price - middle)  # Project width
            else:
                stop_loss = middle
                target = price - 2 * (middle - price)
            
            return StrategySignal(
                action=action,
                symbol=symbol,
                timeframe=timeframe,
                price=price,
                confidence=0.75,
                reason=reason,
                metadata={
                    'upper_band': upper,
                    'lower_band': lower,
                    'bandwidth': bandwidth,
                    'percent_b': percent_b,
                    'volume_ratio': curr_volume / avg_volume if avg_volume > 0 else 1
                },
                stop_loss=round(stop_loss, 2),
                target=round(target, 2)
            )
        
        return None