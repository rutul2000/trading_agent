"""
Multi-Factor Composite Alpha Strategy
Combines Technical, Fundamental, Options, Sentiment, Macro
"""
import logging
from typing import Dict, List, Optional
from ..base import BaseStrategy, StrategySignal, SignalAction, StrategyConfig, MultiFactorStrategy

logger = logging.getLogger(__name__)


class CompositeAlphaStrategy(MultiFactorStrategy):
    """Multi-factor composite alpha strategy"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.min_composite = config.parameters.get('min_composite', 65)
        self.min_technical = config.parameters.get('min_technical', 55)
        self.min_fundamental = config.parameters.get('min_fundamental', 50)
        self.require_positive_factors = config.parameters.get('require_positive_factors', 3)
        self.allow_contrarian = config.parameters.get('allow_contrarian', False)
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        technical: Dict = None,
        fundamental: Dict = None,
        options: Dict = None,
        sentiment: Dict = None,
        macro: Dict = None,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate composite alpha strategy"""
        
        # Use parent's compute_factor_scores
        factor_data = {
            'technical': technical or {},
            'fundamental': fundamental or {},
            'options': options or {},
            'sentiment': sentiment or {},
            'macro': macro or {}
        }
        
        scores = self.compute_factor_scores(symbol, timeframe, **factor_data)
        
        composite = scores.get('composite', 50)
        technical_score = scores.get('technical', 50)
        fundamental_score = scores.get('fundamental', 50)
        options_score = scores.get('options', 50)
        sentiment_score = scores.get('sentiment', 50)
        macro_score = scores.get('macro', 50)
        
        # Check minimum thresholds
        if composite < self.min_composite:
            return None
        
        if technical_score < self.min_technical:
            return None
        
        if fundamental_score < self.min_fundamental:
            return None
        
        # Count positive factors
        factor_scores = [technical_score, fundamental_score, options_score, sentiment_score, macro_score]
        positive_factors = sum(1 for s in factor_scores if s >= 60)
        negative_factors = sum(1 for s in factor_scores if s <= 40)
        
        if positive_factors < self.require_positive_factors:
            return None
        
        # Contrarian check
        if not self.allow_contrarian and negative_factors >= 2:
            return None
        
        # Determine action
        action = None
        reason_parts = []
        
        bullish_factors = sum(1 for s in factor_scores if s >= 60)
        bearish_factors = sum(1 for s in factor_scores if s <= 40)
        
        if bullish_factors >= 4:
            action = SignalAction.BUY
            reason_parts.append(f"Strong bullish alignment ({bullish_factors}/5 factors)")
        elif bullish_factors >= 3 and bearish_factors == 0:
            action = SignalAction.BUY
            reason_parts.append(f"Bullish majority ({bullish_factors}/5 factors)")
        elif bearish_factors >= 4:
            action = SignalAction.SELL
            reason_parts.append(f"Strong bearish alignment ({bearish_factors}/5 factors)")
        elif bearish_factors >= 3 and bullish_factors == 0:
            action = SignalAction.SELL
            reason_parts.append(f"Bearish majority ({bearish_factors}/5 factors)")
        
        if not action:
            return None
        
        price = candles[-1]['close'] if candles else 0
        
        # Build detailed reason
        factor_names = ['Technical', 'Fundamental', 'Options', 'Sentiment', 'Macro']
        for i, (name, score) in enumerate(zip(factor_names, factor_scores)):
            if score >= 60:
                reason_parts.append(f"{name} bullish ({score:.0f})")
            elif score <= 40:
                reason_parts.append(f"{name} bearish ({score:.0f})")
        
        reason = f"Composite: {composite:.1f}; " + "; ".join(reason_parts)
        
        # Stop/Target based on ATR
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
            confidence=min(composite / 100, 0.9),
            reason=reason,
            metadata={
                'factor_scores': scores,
                'positive_factors': positive_factors,
                'negative_factors': negative_factors,
                'composite': composite
            },
            stop_loss=round(stop_loss, 2),
            target=round(target, 2)
        )


class TechFundamentalComboStrategy(MultiFactorStrategy):
    """Technical + Fundamental combination"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.min_tech = config.parameters.get('min_tech', 60)
        self.min_fund = config.parameters.get('min_fund', 55)
        self.fund_weight = config.parameters.get('fund_weight', 0.4)
        self.tech_weight = config.parameters.get('tech_weight', 0.6)
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        technical: Dict = None,
        fundamental: Dict = None,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate Tech + Fundamental combo"""
        
        factor_data = {
            'technical': technical or {},
            'fundamental': fundamental or {},
            'options': {},
            'sentiment': {},
            'macro': {}
        }
        
        scores = self.compute_factor_scores(symbol, timeframe, **factor_data)
        
        tech_score = scores.get('technical', 50)
        fund_score = scores.get('fundamental', 50)
        
        # Weighted composite
        composite = tech_score * self.tech_weight + fund_score * self.fund_weight
        
        if tech_score < self.min_tech or fund_score < self.min_fund:
            return None
        
        if composite < 60:
            return None
        
        # Determine action
        action = None
        if tech_score >= 65 and fund_score >= 60:
            action = SignalAction.BUY
        elif tech_score <= 35 and fund_score <= 40:
            action = SignalAction.SELL
        else:
            return None
        
        price = candles[-1]['close'] if candles else 0
        
        reason = f"Tech: {tech_score:.0f}, Fund: {fund_score:.0f}, Composite: {composite:.1f}"
        
        atr = indicators.get('ATR_14')
        atr_val = atr[-1] if hasattr(atr, '__len__') and atr else price * 0.02
        
        if action == SignalAction.BUY:
            stop_loss = price - 2.5 * atr_val
            target = price + 5 * atr_val
        else:
            stop_loss = price + 2.5 * atr_val
            target = price - 5 * atr_val
        
        return StrategySignal(
            action=action,
            symbol=symbol,
            timeframe=timeframe,
            price=price,
            confidence=min(composite / 100, 0.85),
            reason=reason,
            metadata={
                'technical_score': tech_score,
                'fundamental_score': fund_score,
                'composite': composite
            },
            stop_loss=round(stop_loss, 2),
            target=round(target, 2)
        )


class TechOptionsStrategy(MultiFactorStrategy):
    """Technical + Options flow"""
    
    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.min_tech = config.parameters.get('min_tech', 55)
        self.min_options = config.parameters.get('min_options', 55)
        self.require_pcr_confirm = config.parameters.get('require_pcr_confirm', True)
        self.require_iv_rank = config.parameters.get('require_iv_rank', True)
    
    def evaluate(
        self, 
        symbol: str, 
        timeframe: str, 
        candles: List[Dict],
        indicators: Dict,
        technical: Dict = None,
        options: Dict = None,
        **kwargs
    ) -> Optional[StrategySignal]:
        """Evaluate Tech + Options combo"""
        
        if not options:
            return None
        
        factor_data = {
            'technical': technical or {},
            'fundamental': {},
            'options': options,
            'sentiment': {},
            'macro': {}
        }
        
        scores = self.compute_factor_scores(symbol, timeframe, **factor_data)
        
        tech_score = scores.get('technical', 50)
        opt_score = scores.get('options', 50)
        
        # Additional options checks
        pcr = options.get('pcr_oi', 1)
        iv_rank = options.get('iv_rank', 50)
        
        if self.require_pcr_confirm:
            if action == SignalAction.BUY and pcr < 0.8:
                return None
            if action == SignalAction.SELL and pcr > 1.2:
                return None
        
        if self.require_iv_rank:
            if iv_rank > 80:  # Too high IV
                return None
        
        if tech_score < self.min_tech or opt_score < self.min_options:
            return None
        
        # Weighted
        composite = tech_score * 0.6 + opt_score * 0.4
        
        if composite < 60:
            return None
        
        action = None
        if tech_score >= 60 and opt_score >= 60:
            action = SignalAction.BUY
        elif tech_score <= 40 and opt_score <= 40:
            action = SignalAction.SELL
        else:
            return None
        
        price = candles[-1]['close'] if candles else 0
        
        reason = f"Tech: {tech_score:.0f}, Options: {opt_score:.0f}, PCR: {pcr:.2f}, IV Rank: {iv_rank:.0f}"
        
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
            confidence=min(composite / 100, 0.8),
            reason=reason,
            metadata={
                'technical_score': tech_score,
                'options_score': opt_score,
                'pcr': pcr,
                'iv_rank': iv_rank,
                'composite': composite
            },
            stop_loss=round(stop_loss, 2),
            target=round(target, 2)
        )