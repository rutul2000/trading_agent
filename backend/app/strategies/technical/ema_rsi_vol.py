"""
EMA RSI Volume Strategy
EMA crossover with RSI filter and volume confirmation
"""
from typing import Dict, List, Optional
from ..base import BaseStrategy, StrategySignal, SignalAction, StrategyConfig, TechnicalStrategy
from ...analysis.technical.indicators import TechnicalIndicators
import logging

logger = logging.getLogger(__name__)


class EMARSIVolumeStrategy(TechnicalStrategy):
    """EMA Crossover with RSI and Volume confirmation"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.ema_fast = config.parameters.get('ema_fast', 9)
        self.ema_slow = config.parameters.get('ema_slow', 21)
        self.rsi_period = config.parameters.get('rsi_period', 14)
        self.rsi_buy = config.parameters.get('rsi_buy', 55)
        self.rsi_sell = config.parameters.get('rsi_sell', 45)
        self.volume_confirm = config.parameters.get('volume_confirm', True)
        self.volume_threshold = config.parameters.get('volume_threshold', 1.2)
        
        self.required_indicators = [
            f'EMA_{self.ema_fast}',
            f'EMA_{self.ema_slow}',
            f'RSI_{self.rsi_period}',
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
        """Evaluate EMA RSI Volume strategy"""
        
        if len(candles) < max(self.ema_slow, self.rsi_period) + 5:
            return None
        
        # Get indicator values
        ema_fast = indicators.get(f'EMA_{self.ema_fast}')
        ema_slow = indicators.get(f'EMA_{self.ema_slow}')
        rsi = indicators.get(f'RSI_{self.rsi_period}')
        vol_sma = indicators.get('VOLUME_SMA_20')
        
        if None in [ema_fast, ema_slow, rsi]:
            return None
        
        # Current values
        curr_fast = ema_fast[-1] if hasattr(ema_fast, '__len__') else ema_fast
        curr_slow = ema_slow[-1] if hasattr(ema_slow, '__len__') else ema_slow
        prev_fast = ema_fast[-2] if hasattr(ema_fast, '__len__') and len(ema_fast) > 1 else curr_fast
        prev_slow = ema_slow[-2] if hasattr(ema_slow, '__len__') and len(ema_slow) > 1 else curr_slow
        curr_rsi = rsi[-1] if hasattr(rsi, '__len__') else rsi
        curr_volume = candles[-1]['volume']
        avg_volume = vol_sma[-1] if hasattr(vol_sma, '__len__') and vol_sma else curr_volume
        
        price = candles[-1]['close']
        
        # Volume confirmation
        volume_ok = True
        if self.volume_confirm:
            volume_ok = curr_volume > avg_volume * self.volume_threshold
        
        # BUY: Fast EMA crosses above Slow EMA + RSI > buy threshold + volume
        buy_crossover = prev_fast <= prev_slow and curr_fast > curr_slow
        buy_rsi = curr_rsi > self.rsi_buy
        
        # SELL: Fast EMA crosses below Slow EMA + RSI < sell threshold + volume
        sell_crossover = prev_fast >= prev_slow and curr_fast < curr_slow
        sell_rsi = curr_rsi < self.rsi_sell
        
        action = None
        reason = ""
        
        if buy_crossover and buy_rsi and volume_ok:
            action = SignalAction.BUY
            reason = f"EMA{self.ema_fast} crossed above EMA{self.ema_slow}; RSI={curr_rsi:.1f} > {self.rsi_buy}; Volume confirmed"
        elif sell_crossover and sell_rsi and volume_ok:
            action = SignalAction.SELL
            reason = f"EMA{self.ema_fast} crossed below EMA{self.ema_slow}; RSI={curr_rsi:.1f} < {self.rsi_sell}; Volume confirmed"
        
        if action:
            # Calculate stop loss and target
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
                confidence=0.75,
                reason=reason,
                metadata={
                    'ema_fast': curr_fast,
                    'ema_slow': curr_slow,
                    'rsi': curr_rsi,
                    'volume_ratio': curr_volume / avg_volume if avg_volume > 0 else 1
                },
                stop_loss=round(stop_loss, 2),
                target=round(target, 2)
            )
        
        return None


class EMARSIVolumeAdvancedStrategy(TechnicalStrategy):
    """Advanced EMA RSI Volume with multiple timeframe confirmation"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.ema_fast = config.parameters.get('ema_fast', 9)
        self.ema_slow = config.parameters.get('ema_slow', 21)
        self.rsi_period = config.parameters.get('rsi_period', 14)
        self.rsi_buy = config.parameters.get('rsi_buy', 55)
        self.rsi_sell = config.parameters.get('rsi_sell', 45)
        self.volume_confirm = config.parameters.get('volume_confirm', True)
        self.volume_threshold = config.parameters.get('volume_threshold', 1.2)
        self.mtf_confirm = config.parameters.get('mtf_confirm', True)  # Multi-timeframe
        self.higher_tf = config.parameters.get('higher_tf', '15minute')
        
        self.required_indicators = [
            f'EMA_{self.ema_fast}',
            f'EMA_{self.ema_slow}',
            f'RSI_{self.rsi_period}',
            'VOLUME_SMA_20',
            'ADX_14'
        ]
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        mtf_data: Dict[str, Dict] = None,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate with optional multi-timeframe confirmation"""
        
        # Base signal
        base_signal = self._base_evaluate(symbol, timeframe, candles, indicators)
        if not base_signal:
            return None
        
        # Multi-timeframe confirmation
        if self.mtf_confirm and mtf_data:
            higher_indicators = mtf_data.get(self.higher_tf, {})
            if higher_indicators:
                if not self._confirm_higher_tf(base_signal.action, higher_indicators):
                    logger.info(f"MTF confirmation failed for {symbol} {timeframe}")
                    return None
        
        # Additional filter: ADX for trend strength
        adx = indicators.get('ADX_14')
        if adx:
            adx_val = adx[-1] if hasattr(adx, '__len__') else adx
            if adx_val < 20:
                # Weak trend, reduce confidence
                base_signal.confidence *= 0.7
                base_signal.reason += " (Weak ADX)"
        
        return base_signal
    
    def _base_evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict
    ) -> Optional[StrategySignal]:
        """Base evaluation logic"""
        if len(candles) < max(self.ema_slow, self.rsi_period) + 5:
            return None
        
        ema_fast = indicators.get(f'EMA_{self.ema_fast}')
        ema_slow = indicators.get(f'EMA_{self.ema_slow}')
        rsi = indicators.get(f'RSI_{self.rsi_period}')
        vol_sma = indicators.get('VOLUME_SMA_20')
        
        if None in [ema_fast, ema_slow, rsi]:
            return None
        
        curr_fast = ema_fast[-1] if hasattr(ema_fast, '__len__') else ema_fast
        curr_slow = ema_slow[-1] if hasattr(ema_slow, '__len__') else ema_slow
        prev_fast = ema_fast[-2] if hasattr(ema_fast, '__len__') and len(ema_fast) > 1 else curr_fast
        prev_slow = ema_slow[-2] if hasattr(ema_slow, '__len__') and len(ema_slow) > 1 else curr_slow
        curr_rsi = rsi[-1] if hasattr(rsi, '__len__') else rsi
        curr_volume = candles[-1]['volume']
        avg_volume = vol_sma[-1] if hasattr(vol_sma, '__len__') and vol_sma else curr_volume
        
        price = candles[-1]['close']
        
        volume_ok = True
        if self.volume_confirm:
            volume_ok = curr_volume > avg_volume * self.volume_threshold
        
        buy_crossover = prev_fast <= prev_slow and curr_fast > curr_slow
        buy_rsi = curr_rsi > self.rsi_buy
        
        sell_crossover = prev_fast >= prev_slow and curr_fast < curr_slow
        sell_rsi = curr_rsi < self.rsi_sell
        
        action = None
        reason = ""
        
        if buy_crossover and buy_rsi and volume_ok:
            action = SignalAction.BUY
            reason = f"EMA{self.ema_fast} crossed above EMA{self.ema_slow}; RSI={curr_rsi:.1f} > {self.rsi_buy}; Volume confirmed"
        elif sell_crossover and sell_rsi and volume_ok:
            action = SignalAction.SELL
            reason = f"EMA{self.ema_fast} crossed below EMA{self.ema_slow}; RSI={curr_rsi:.1f} < {self.rsi_sell}; Volume confirmed"
        
        if action:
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
                confidence=0.8,
                reason=reason,
                metadata={
                    'ema_fast': curr_fast,
                    'ema_slow': curr_slow,
                    'rsi': curr_rsi,
                    'volume_ratio': curr_volume / avg_volume if avg_volume > 0 else 1
                },
                stop_loss=round(stop_loss, 2),
                target=round(target, 2)
            )
        
        return None
    
    def _confirm_higher_tf(self, action: SignalAction, higher_indicators: Dict) -> bool:
        """Confirm signal aligns with higher timeframe"""
        # Check higher timeframe trend
        ema_fast = higher_indicators.get('EMA_9') or higher_indicators.get('EMA_20')
        ema_slow = higher_indicators.get('EMA_21') or higher_indicators.get('EMA_50')
        
        if ema_fast and ema_slow:
            hf = ema_fast[-1] if hasattr(ema_fast, '__len__') else ema_fast
            hs = ema_slow[-1] if hasattr(ema_slow, '__len__') else ema_slow
            
            higher_trend_bullish = hf > hs
            higher_trend_bearish = hf < hs
            
            if action == SignalAction.BUY and not higher_trend_bullish:
                return False
            if action == SignalAction.SELL and not higher_trend_bearish:
                return False
        
        return True