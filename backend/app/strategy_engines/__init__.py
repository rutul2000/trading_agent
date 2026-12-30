"""Independent trading strategy engines and shared recommendation layer."""

from .core import EngineSignal, EngineType
from .equity import EquityEngine
from .options import OptionsEngine
from .futures import FuturesEngine
from .market import MarketEngine
from .recommendation import RecommendationEngine, Recommendation

__all__ = [
    "EngineSignal", "EngineType", "EquityEngine", "OptionsEngine",
    "FuturesEngine", "MarketEngine", "RecommendationEngine", "Recommendation",
]
