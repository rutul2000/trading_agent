"""
MACD Crossover Strategy
"""
import logging
from typing import Dict, List, Optional
from ..base import BaseStrategy, StrategySignal, SignalAction, StrategyConfig, TechnicalStrategy

logger = logging.getLogger(__name__)


class MACDCrossoverStrategy(TechnicalStrategy):
    """MACD Line crosses Signal Line"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.fast_period = config.parameters.get('fast_period', 12)
        self.slow_period = config.parameters.get('slow_period', 26)
        self.signal_period = config.parameters.get('signal_period', 9)
        self.histogram_confirm = config.parameters.get('histogram_confirm', True)
        self.zero_line_filter = config.parameters.get('zero_line_filter', False)
        
        self.required_indicators = ['MACD']
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate MACD Crossover strategy"""
        
        if len(candles) < self.slow_period + self.signal_period + 5:
            return None
        
        macd_data = indicators.get('MACD')
        if not macd_data:
            return None
        
        # MACD data structure: {'macd': [], 'signal': [], 'histogram': []}
        # Or from pandas-ta: single values
        if isinstance(macd_data, dict):
            macd_line = macd_data.get('macd', [])
            signal_line = macd_data.get('signal', [])
            histogram = macd_data.get('histogram', [])
        else:
            # Assume it's the latest values
            return None
        
        if len(macd_line) < 2 or len(signal_line) < 2:
            return None
        
        curr_macd = macd_line[-1]
        prev_macd = macd_line[-2]
        curr_signal = signal_line[-1]
        prev_signal = signal_line[-2]
        curr_hist = histogram[-1] if histogram else curr_macd - curr_signal
        prev_hist = histogram[-2] if histogram and len(histogram) > 1 else prev_macd - prev_signal
        
        price = candles[-1]['close']
        
        # Zero line filter
        if self.zero_line_filter:
            if curr_macd < 0 and curr_signal < 0:
                # Only allow buys above zero line
                pass  # Will filter below
        
        # BUY: MACD crosses above Signal
        buy_cross = prev_macd <= prev_signal and curr_macd > curr_signal
        buy_hist = curr_hist > prev_hist if self.histogram_confirm else True
        buy_zero = curr_macd > 0 if self.zero_line_filter else True
        
        # SELL: MACD crosses below Signal
        sell_cross = prev_macd >= prev_signal and curr_macd < curr_signal
        sell_hist = curr_hist < prev_hist if self.histogram_confirm else True
        sell_zero = curr_macd < 0 if self.zero_line_filter else True
        
        action = None
        reason = ""
        
        if buy_cross and buy_hist and buy_zero:
            action = SignalAction.BUY
            reason = f"MACD crossed above Signal; Histogram {'rising' if buy_hist else 'falling'}"
            if self.zero_line_filter:
                reason += "; Above zero line"
        elif sell_cross and sell_hist and sell_zero:
            action = SignalAction.SELL
            reason = f"MACD crossed below Signal; Histogram {'falling' if sell_hist else 'rising'}"
            if self.zero_line_filter:
                reason += "; Below zero line"
        
        if action:
            # Stop/Target based on ATR
            atr = indicators.get('ATR_14')
            atr_val = atr[-1] if hasattr(atr, '__len__') and atr else price * 0.02
            
            if action == SignalAction.BUY:
                stop_loss = price - 2 * atr_val
                target = price + 3 * atr_val
            else:
                stop_loss = price + 2 * atr_val
                target = price - 3 * atr_val
            
            return StrategySignal(
                action=action,
                symbol=symbol,
                timeframe=timeframe,
                price=price,
                confidence=0.7,
                reason=reason,
                metadata={
                    'macd': curr_macd,
                    'signal': curr_signal,
                    'histogram': curr_hist
                },
                stop_loss=round(stop_loss, 2),
                target=round(target, 2)
            )
        
        return None


class MACDZeroLineStrategy(TechnicalStrategy):
    """MACD Zero Line Crossover"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.fast_period = config.parameters.get('fast_period', 12)
        self.slow_period = config.parameters.get('slow_period', 26)
        self.signal_period = config.parameters.get('signal_period', 9)
        self.require_histogram = config.parameters.get('require_histogram', True)
        
        self.required_indicators = ['MACD']
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate MACD Zero Line strategy"""
        
        macd_data = indicators.get('MACD')
        if not macd_data or not isinstance(macd_data, dict):
            return None
        
        macd_line = macd_data.get('macd', [])
        histogram = macd_data.get('histogram', [])
        
        if len(macd_line) < 2:
            return None
        
        curr_macd = macd_line[-1]
        prev_macd = macd_line[-2]
        curr_hist = histogram[-1] if histogram else 0
        prev_hist = histogram[-2] if histogram and len(histogram) > 1 else 0
        
        price = candles[-1]['close']
        
        # BUY: MACD crosses above zero
        buy_cross = prev_macd <= 0 and curr_macd > 0
        buy_hist = curr_hist > 0 if self.require_histogram else True
        
        # SELL: MACD crosses below zero
        sell_cross = prev_macd >= 0 and curr_macd < 0
        sell_hist = curr_hist < 0 if self.require_histogram else True
        
        action = None
        reason = ""
        
        if buy_cross and buy_hist:
            action = SignalAction.BUY
            reason = f"MACD crossed above zero line; Histogram positive"
        elif sell_cross and sell_hist:
            action = SignalAction.SELL
            reason = f"MACD crossed below zero line; Histogram negative"
        
        if action:
            atr = indicators.get('ATR_14')
            atr_val = atr[-1] if hasattr(atr, '__len__') and atr else price * 0.02
            
            if action == SignalAction.BUY:
                stop_loss = price - 2 * atr_val
                target = price + 4 * atr_val
            else:
                stop_loss = price + 2 * atr_val
                target = price - 4 * atr_val
            
            return StrategySignal(
                action=action,
                symbol=symbol,
                timeframe=timeframe,
                price=price,
                confidence=0.65,
                reason=reason,
                metadata={
                    'macd': curr_macd,
                    'histogram': curr_hist
                },
                stop_loss=round(stop_loss, 2),
                target=round(target, 2)
            )
        
        return None