"""
Volume Breakout Strategy
Price breakout with volume confirmation
"""
import logging
from typing import Dict, List, Optional
from ..base import BaseStrategy, StrategySignal, SignalAction, StrategyConfig, TechnicalStrategy

logger = logging.getLogger(__name__)


class VolumeBreakoutStrategy(TechnicalStrategy):
    """Price breakout with volume surge"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.lookback = config.parameters.get('lookback', 20)  # Donchian channel period
        self.volume_multiplier = config.parameters.get('volume_multiplier', 2.0)
        self.price_threshold = config.parameters.get('price_threshold', 0.005)  # 0.5% breakout
        self.require_consolidation = config.parameters.get('require_consolidation', True)
        self.consolidation_period = config.parameters.get('consolidation_period', 10)
        self.max_range_pct = config.parameters.get('max_range_pct', 0.03)  # 3% range
        
        self.required_indicators = [
            'VOLUME_SMA_20',
            'DONCHIAN_CHANNELS'
        ]
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate Volume Breakout strategy"""
        
        if len(candles) < self.lookback + 5:
            return None
        
        dc = indicators.get('DONCHIAN_CHANNELS')
        vol_sma = indicators.get('VOLUME_SMA_20')
        
        if not dc or not vol_sma:
            return None
        
        upper = dc.get('upper')
        lower = dc.get('lower')
        middle = dc.get('middle')
        
        if upper is None or lower is None:
            return None
        
        curr_volume = candles[-1]['volume']
        avg_volume = vol_sma[-1] if hasattr(vol_sma, '__len__') and vol_sma else curr_volume
        
        price = candles[-1]['close']
        prev_close = candles[-2]['close'] if len(candles) > 1 else price
        prev_high = candles[-2]['high']
        prev_low = candles[-2]['low']
        
        volume_surge = curr_volume > avg_volume * self.volume_multiplier
        
        # Consolidation check
        consolidation_ok = True
        if self.require_consolidation and len(candles) >= self.consolidation_period:
            recent = candles[-self.consolidation_period:]
            highs = [c['high'] for c in recent]
            lows = [c['low'] for c in recent]
            range_pct = (max(highs) - min(lows)) / min(lows)
            consolidation_ok = range_pct < self.max_range_pct
        
        # BUY: Break above upper Donchian (resistance)
        breakout_up = prev_high <= upper and price > upper * (1 + self.price_threshold)
        
        # SELL: Break below lower Donchian (support)
        breakout_down = prev_low >= lower and price < lower * (1 - self.price_threshold)
        
        action = None
        reason = ""
        
        if breakout_up and volume_surge and consolidation_ok:
            action = SignalAction.BUY
            reason = f"Broke resistance ({upper:.2f}) with volume; Vol ratio={curr_volume/avg_volume:.1f}"
        elif breakout_down and volume_surge and consolidation_ok:
            action = SignalAction.SELL
            reason = f"Broke support ({lower:.2f}) with volume; Vol ratio={curr_volume/avg_volume:.1f}"
        
        if action:
            atr = indicators.get('ATR_14')
            atr_val = atr[-1] if hasattr(atr, '__len__') and atr else price * 0.02
            
            if action == SignalAction.BUY:
                stop_loss = middle  # Middle of channel
                target = price + (upper - lower)  # Channel width projection
            else:
                stop_loss = middle
                target = price - (upper - lower)
            
            return StrategySignal(
                action=action,
                symbol=symbol,
                timeframe=timeframe,
                price=price,
                confidence=0.8,
                reason=reason,
                metadata={
                    'upper_channel': upper,
                    'lower_channel': lower,
                    'channel_width': upper - lower,
                    'volume_ratio': curr_volume / avg_volume if avg_volume > 0 else 1,
                    'consolidation': consolidation_ok
                },
                stop_loss=round(stop_loss, 2),
                target=round(target, 2)
            )
        
        return None


class VolumeClimaxStrategy(TechnicalStrategy):
    """Volume Climax Reversal (Exhaustion)"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.volume_lookback = config.parameters.get('volume_lookback', 50)
        self.climax_multiplier = config.parameters.get('climax_multiplier', 3.0)
        self.price_reversal = config.parameters.get('price_reversal', True)
        self.require_doji = config.parameters.get('require_doji', False)
        
        self.required_indicators = ['VOLUME_SMA_20']
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate Volume Climax Reversal"""
        
        if len(candles) < self.volume_lookback + 5:
            return None
        
        vol_sma = indicators.get('VOLUME_SMA_20')
        if not vol_sma:
            return None
        
        # Use longer lookback for climax detection
        recent_volumes = [c['volume'] for c in candles[-self.volume_lookback:]]
        avg_vol = sum(recent_volumes) / len(recent_volumes)
        
        curr_volume = candles[-1]['volume']
        prev_volume = candles[-2]['volume']
        
        # Volume climax
        is_climax = curr_volume > avg_vol * self.climax_multiplier
        
        if not is_climax:
            return None
        
        price = candles[-1]['close']
        open_price = candles[-1]['open']
        high = candles[-1]['high']
        low = candles[-1]['low']
        prev_close = candles[-2]['close']
        
        # Candle analysis
        body = abs(price - open_price)
        range_ = high - low
        body_ratio = body / range_ if range_ > 0 else 0
        
        is_doji = body_ratio < 0.1
        is_hammer = (price > open_price) and (open_price - low) > 2 * body
        is_shooting_star = (price < open_price) and (high - open_price) > 2 * body
        
        # BUY climax: High volume, price down, hammer/doji at support
        buy_climax = (price < prev_close) and (is_hammer or (is_doji and self.require_doji))
        
        # SELL climax: High volume, price up, shooting star/doji at resistance
        sell_climax = (price > prev_close) and (is_shooting_star or (is_doji and self.require_doji))
        
        action = None
        reason = ""
        
        if buy_climax:
            action = SignalAction.BUY
            reason = f"Volume climax ({curr_volume/avg_vol:.1f}x avg); Hammer/Doji reversal"
        elif sell_climax:
            action = SignalAction.SELL
            reason = f"Volume climax ({curr_volume/avg_vol:.1f}x avg); Shooting Star/Doji reversal"
        
        if action:
            atr = indicators.get('ATR_14')
            atr_val = atr[-1] if hasattr(atr, '__len__') and atr else price * 0.02
            
            if action == SignalAction.BUY:
                stop_loss = low - 0.5 * atr_val
                target = price + 3 * (price - low)
            else:
                stop_loss = high + 0.5 * atr_val
                target = price - 3 * (high - price)
            
            return StrategySignal(
                action=action,
                symbol=symbol,
                timeframe=timeframe,
                price=price,
                confidence=0.7,
                reason=reason,
                metadata={
                    'volume_ratio': curr_volume / avg_vol,
                    'body_ratio': body_ratio,
                    'candle_type': 'hammer' if is_hammer else 'shooting_star' if is_shooting_star else 'doji' if is_doji else 'normal'
                },
                stop_loss=round(stop_loss, 2),
                target=round(target, 2)
            )
        
        return None