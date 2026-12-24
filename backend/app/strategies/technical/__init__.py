from .ema_rsi_vol import EMARSIVolumeStrategy, EMARSIVolumeAdvancedStrategy
from .macd_cross import MACDCrossoverStrategy, MACDZeroLineStrategy
from .bollinger_mean_rev import BollingerMeanReversionStrategy, BollingerBreakoutStrategy
from .supertrend import SuperTrendStrategy, SuperTrendMTFStrategy
from .vwap_reclaim import VWAPReclaimStrategy, AnchoredVWAPStrategy
from .volume_breakout import VolumeBreakoutStrategy, VolumeClimaxStrategy

from ..base import StrategyRegistry

# Register all technical strategies
StrategyRegistry.register('EMA_RSI_Volume', EMARSIVolumeStrategy)
StrategyRegistry.register('EMA_RSI_Volume_Advanced', EMARSIVolumeAdvancedStrategy)
StrategyRegistry.register('MACD_Crossover', MACDCrossoverStrategy)
StrategyRegistry.register('MACD_Zero_Line', MACDZeroLineStrategy)
StrategyRegistry.register('Bollinger_Mean_Reversion', BollingerMeanReversionStrategy)
StrategyRegistry.register('Bollinger_Breakout', BollingerBreakoutStrategy)
StrategyRegistry.register('SuperTrend', SuperTrendStrategy)
StrategyRegistry.register('SuperTrend_MTF', SuperTrendMTFStrategy)
StrategyRegistry.register('VWAP_Reclaim', VWAPReclaimStrategy)
StrategyRegistry.register('Anchored_VWAP', AnchoredVWAPStrategy)
StrategyRegistry.register('Volume_Breakout', VolumeBreakoutStrategy)
StrategyRegistry.register('Volume_Climax', VolumeClimaxStrategy)

__all__ = [
    'EMARSIVolumeStrategy',
    'EMARSIVolumeAdvancedStrategy',
    'MACDCrossoverStrategy',
    'MACDZeroLineStrategy',
    'BollingerMeanReversionStrategy',
    'BollingerBreakoutStrategy',
    'SuperTrendStrategy',
    'SuperTrendMTFStrategy',
    'VWAPReclaimStrategy',
    'AnchoredVWAPStrategy',
    'VolumeBreakoutStrategy',
    'VolumeClimaxStrategy',
]