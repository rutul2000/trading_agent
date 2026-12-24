from .composite_alpha import CompositeAlphaStrategy, TechFundamentalComboStrategy, TechOptionsStrategy

from ..base import StrategyRegistry

# Register multi-factor strategies
StrategyRegistry.register('Composite_Alpha', CompositeAlphaStrategy)
StrategyRegistry.register('Tech_Fundamental_Combo', TechFundamentalComboStrategy)
StrategyRegistry.register('Tech_Options_Combo', TechOptionsStrategy)

__all__ = [
    'CompositeAlphaStrategy',
    'TechFundamentalComboStrategy',
    'TechOptionsStrategy',
]