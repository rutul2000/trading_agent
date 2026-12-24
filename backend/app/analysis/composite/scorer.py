"""
Composite Multi-Factor Scoring Engine
Combines Technical, Fundamental, Options, Sentiment, Macro analysis
"""
import logging
from datetime import datetime, date
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum
import numpy as np

logger = logging.getLogger(__name__)


class Timeframe(Enum):
    INTRADAY = "intraday"       # 1m-1h, scalping/day trading
    SWING = "swing"             # 1d-1w, swing trading
    POSITIONAL = "positional"   # 1w-3m, position trading
    LONGTERM = "longterm"       # 3m+, investing


class MarketRegime(Enum):
    BULL_TRENDING = "bull_trending"
    BULL_VOLATILE = "bull_volatile"
    BEAR_TRENDING = "bear_trending"
    BEAR_VOLATILE = "bear_volatile"
    SIDEWAYS = "sideways"
    HIGH_VOLATILITY = "high_volatility"
    LOW_VOLATILITY = "low_volatility"


@dataclass
class FactorScore:
    """Individual factor score"""
    name: str
    score: float  # 0-100
    weight: float
    details: Dict = field(default_factory=dict)
    confidence: float = 1.0  # 0-1


@dataclass
class CompositeResult:
    """Complete composite analysis"""
    symbol: str
    timeframe: Timeframe
    date: date
    
    # Factor scores
    technical: FactorScore
    fundamental: FactorScore
    options: FactorScore
    sentiment: FactorScore
    macro: FactorScore
    
    # Composite
    composite_score: float
    regime: MarketRegime
    ranking: int  # Universe rank
    
    # Recommendations
    action: str  # STRONG_BUY, BUY, HOLD, SELL, STRONG_SELL
    confidence: float
    key_drivers: List[str]
    risks: List[str]
    
    # Details
    factor_breakdown: Dict
    shap_values: Dict  # Feature attribution


class CompositeScorer:
    """Multi-factor composite scoring engine"""
    
    def __init__(self, weights: Dict[str, float] = None):
        # Default weights by timeframe
        self.weights = weights or {
            Timeframe.INTRADAY: {
                'technical': 0.55,
                'fundamental': 0.05,
                'options': 0.25,
                'sentiment': 0.10,
                'macro': 0.05
            },
            Timeframe.SWING: {
                'technical': 0.40,
                'fundamental': 0.20,
                'options': 0.20,
                'sentiment': 0.10,
                'macro': 0.10
            },
            Timeframe.POSITIONAL: {
                'technical': 0.30,
                'fundamental': 0.35,
                'options': 0.10,
                'sentiment': 0.10,
                'macro': 0.15
            },
            Timeframe.LONGTERM: {
                'technical': 0.15,
                'fundamental': 0.50,
                'options': 0.05,
                'sentiment': 0.10,
                'macro': 0.20
            }
        }
        
        self.regime_detector = MarketRegimeDetector()
    
    def score(
        self,
        symbol: str,
        timeframe: Timeframe,
        technical_data: Dict,
        fundamental_data: Dict,
        options_data: Dict,
        sentiment_data: Dict,
        macro_data: Dict,
        universe_rank: int = 0
    ) -> CompositeResult:
        """Compute composite score"""
        
        tf_weights = self.weights.get(timeframe, self.weights[Timeframe.SWING])
        
        # Score each factor
        technical = self._score_technical(technical_data, tf_weights['technical'])
        fundamental = self._score_fundamental(fundamental_data, tf_weights['fundamental'])
        options = self._score_options(options_data, tf_weights['options'])
        sentiment = self._score_sentiment(sentiment_data, tf_weights['sentiment'])
        macro = self._score_macro(macro_data, tf_weights['macro'])
        
        # Detect regime
        regime = self.regime_detector.detect(technical_data, macro_data)
        
        # Adjust weights based on regime
        adjusted_weights = self._adjust_weights_for_regime(tf_weights, regime)
        
        # Compute composite
        factors = {
            'technical': technical,
            'fundamental': fundamental,
            'options': options,
            'sentiment': sentiment,
            'macro': macro
        }
        
        composite_score = sum(
            factors[name].score * adjusted_weights[name] 
            for name in adjusted_weights
        )
        
        # Determine action
        action, confidence = self._determine_action(composite_score, factors, regime)
        
        # Key drivers and risks
        key_drivers = self._get_key_drivers(factors, adjusted_weights)
        risks = self._get_risks(factors, regime)
        
        # SHAP-style attribution
        shap_values = self._compute_shap(factors, adjusted_weights, composite_score)
        
        return CompositeResult(
            symbol=symbol,
            timeframe=timeframe,
            date=date.today(),
            technical=technical,
            fundamental=fundamental,
            options=options,
            sentiment=sentiment,
            macro=macro,
            composite_score=round(composite_score, 1),
            regime=regime,
            ranking=universe_rank,
            action=action,
            confidence=confidence,
            key_drivers=key_drivers,
            risks=risks,
            factor_breakdown={name: f.score for name, f in factors.items()},
            shap_values=shap_values
        )
    
    def _score_technical(self, data: Dict, weight: float) -> FactorScore:
        """Score technical analysis (0-100)"""
        if not data:
            return FactorScore('technical', 50, weight, {'error': 'No data'})
        
        scores = []
        details = {}
        
        # Trend (30%)
        trend_score = 50
        if data.get('trend'):
            trend = data['trend']
            if trend == 'strong_uptrend': trend_score = 90
            elif trend == 'uptrend': trend_score = 70
            elif trend == 'downtrend': trend_score = 30
            elif trend == 'strong_downtrend': trend_score = 10
        scores.append(('trend', trend_score, 0.3))
        details['trend'] = trend_score
        
        # Momentum (25%)
        mom_score = 50
        rsi = data.get('rsi', 50)
        if rsi >= 70: mom_score = 30  # Overbought
        elif rsi >= 60: mom_score = 70
        elif rsi >= 40: mom_score = 60
        elif rsi >= 30: mom_score = 40
        else: mom_score = 70  # Oversold bounce potential
        scores.append(('momentum', mom_score, 0.25))
        details['momentum'] = mom_score
        details['rsi'] = rsi
        
        # MACD (15%)
        macd_score = 50
        macd = data.get('macd', {})
        if macd.get('crossover') == 'bullish': macd_score = 80
        elif macd.get('crossover') == 'bearish': macd_score = 20
        elif macd.get('histogram', 0) > 0: macd_score = 65
        else: macd_score = 35
        scores.append(('macd', macd_score, 0.15))
        details['macd'] = macd_score
        
        # Volume (10%)
        vol_score = 50
        vol_ratio = data.get('volume_ratio', 1)
        if vol_ratio > 2: vol_score = 80
        elif vol_ratio > 1.5: vol_score = 65
        elif vol_ratio < 0.5: vol_score = 30
        scores.append(('volume', vol_score, 0.1))
        details['volume'] = vol_score
        
        # Support/Resistance (10%)
        sr_score = 50
        near_support = data.get('near_support', False)
        near_resistance = data.get('near_resistance', False)
        if near_support and not near_resistance: sr_score = 75
        elif near_resistance and not near_support: sr_score = 25
        scores.append(('support_resistance', sr_score, 0.1))
        details['support_resistance'] = sr_score
        
        # Patterns (10%)
        pattern_score = 50
        pattern = data.get('pattern')
        if pattern in ['breakout', 'cup_handle', 'ascending_triangle']: pattern_score = 80
        elif pattern in ['breakdown', 'head_shoulders', 'descending_triangle']: pattern_score = 20
        elif pattern in ['bull_flag', 'pennant']: pattern_score = 70
        elif pattern in ['bear_flag']: pattern_score = 30
        scores.append(('patterns', pattern_score, 0.1))
        details['patterns'] = pattern_score
        
        # Weighted average
        total_weight = sum(w for _, _, w in scores)
        final_score = sum(s * w for _, s, w in scores) / total_weight if total_weight > 0 else 50
        
        return FactorScore('technical', round(final_score, 1), weight, details)
    
    def _score_fundamental(self, data: Dict, weight: float) -> FactorScore:
        """Score fundamental analysis (0-100)"""
        if not data:
            return FactorScore('fundamental', 50, weight, {'error': 'No data'})
        
        scores = []
        details = {}
        
        # Valuation (25%)
        val_score = 50
        pe = data.get('pe_ratio')
        if pe:
            if pe < 10: val_score = 90
            elif pe < 15: val_score = 75
            elif pe < 20: val_score = 60
            elif pe < 30: val_score = 45
            elif pe < 50: val_score = 30
            else: val_score = 15
        scores.append(('valuation', val_score, 0.25))
        details['valuation'] = val_score
        
        # Quality (25%)
        qual_score = 50
        roe = data.get('roe', 0)
        f_score = data.get('piotroski_f_score')
        if roe > 20 and (f_score or 0) >= 7: qual_score = 90
        elif roe > 15 and (f_score or 0) >= 5: qual_score = 75
        elif roe > 10: qual_score = 60
        elif roe > 5: qual_score = 40
        else: qual_score = 20
        scores.append(('quality', qual_score, 0.25))
        details['quality'] = qual_score
        
        # Growth (20%)
        growth_score = 50
        rev_growth = data.get('revenue_growth_yoy', 0)
        earn_growth = data.get('earnings_growth_yoy', 0)
        avg_growth = (rev_growth + earn_growth) / 2
        if avg_growth > 25: growth_score = 90
        elif avg_growth > 15: growth_score = 75
        elif avg_growth > 10: growth_score = 65
        elif avg_growth > 5: growth_score = 55
        elif avg_growth > 0: growth_score = 45
        else: growth_score = 30
        scores.append(('growth', growth_score, 0.2))
        details['growth'] = growth_score
        
        # Financial Health (15%)
        health_score = 50
        de = data.get('debt_equity', 1)
        ic = data.get('interest_coverage', 1)
        cr = data.get('current_ratio', 1)
        if de < 0.3 and ic > 5 and cr > 2: health_score = 90
        elif de < 0.5 and ic > 3 and cr > 1.5: health_score = 75
        elif de < 1 and ic > 2 and cr > 1: health_score = 60
        else: health_score = 35
        scores.append(('financial_health', health_score, 0.15))
        details['financial_health'] = health_score
        
        # Ownership (10%)
        own_score = 50
        promoter = data.get('promoter_holding', 0)
        fii = data.get('fii_holding', 0)
        if promoter > 50 and fii > 15: own_score = 80
        elif promoter > 40: own_score = 65
        elif promoter < 30: own_score = 40
        scores.append(('ownership', own_score, 0.1))
        details['ownership'] = own_score
        
        # Altman Z (5%)
        z_score = 50
        altman = data.get('altman_z_score')
        if altman:
            if altman > 3: z_score = 90
            elif altman > 1.8: z_score = 60
            else: z_score = 20
        scores.append(('altman_z', z_score, 0.05))
        details['altman_z'] = z_score
        
        total_weight = sum(w for _, _, w in scores)
        final_score = sum(s * w for _, s, w in scores) / total_weight if total_weight > 0 else 50
        
        return FactorScore('fundamental', round(final_score, 1), weight, details)
    
    def _score_options(self, data: Dict, weight: float) -> FactorScore:
        """Score options flow analysis (0-100)"""
        if not data:
            return FactorScore('options', 50, weight, {'error': 'No data'})
        
        scores = []
        details = {}
        
        # PCR (30%)
        pcr = data.get('pcr_oi', 1)
        pcr_score = 50
        if pcr > 1.3: pcr_score = 80  # Bullish
        elif pcr > 1.1: pcr_score = 65
        elif pcr > 0.9: pcr_score = 50
        elif pcr > 0.7: pcr_score = 35
        else: pcr_score = 20
        scores.append(('pcr', pcr_score, 0.3))
        details['pcr'] = pcr_score
        
        # Max Pain vs Spot (20%)
        mp_score = 50
        spot = data.get('spot', 0)
        max_pain = data.get('max_pain', 0)
        if spot > 0 and max_pain > 0:
            diff_pct = (spot - max_pain) / spot * 100
            if diff_pct > 2: mp_score = 70  # Above max pain
            elif diff_pct < -2: mp_score = 30  # Below max pain
        scores.append(('max_pain', mp_score, 0.2))
        details['max_pain'] = mp_score
        
        # IV Rank (20%)
        iv_score = 50
        iv_rank = data.get('iv_rank', 50)
        if iv_rank < 20: iv_score = 80  # Low IV good for buyers
        elif iv_rank < 40: iv_score = 65
        elif iv_rank < 60: iv_score = 50
        elif iv_rank < 80: iv_score = 40
        else: iv_score = 25  # High IV good for sellers
        scores.append(('iv_rank', iv_score, 0.2))
        details['iv_rank'] = iv_score
        
        # OI Change Analysis (15%)
        oi_score = 50
        oi_analysis = data.get('oi_change_analysis', {})
        long_build = len(oi_analysis.get('long_buildup', []))
        short_cover = len(oi_analysis.get('short_covering', []))
        short_build = len(oi_analysis.get('short_buildup', []))
        long_unwind = len(oi_analysis.get('long_unwinding', []))
        
        bullish_oi = long_build + short_cover
        bearish_oi = short_build + long_unwind
        
        if bullish_oi > bearish_oi * 2: oi_score = 75
        elif bullish_oi > bearish_oi: oi_score = 60
        elif bearish_oi > bullish_oi * 2: oi_score = 25
        elif bearish_oi > bullish_oi: oi_score = 40
        scores.append(('oi_changes', oi_score, 0.15))
        details['oi_changes'] = oi_score
        
        # Strategy Signals (15%)
        strat_score = 50
        strategies = data.get('strategies', [])
        bullish_strats = sum(1 for s in strategies if s.get('bias') == 'bullish')
        bearish_strats = sum(1 for s in strategies if s.get('bias') == 'bearish')
        if bullish_strats > bearish_strats: strat_score = 70
        elif bearish_strats > bullish_strats: strat_score = 30
        scores.append(('strategies', strat_score, 0.15))
        details['strategies'] = strat_score
        
        total_weight = sum(w for _, _, w in scores)
        final_score = sum(s * w for _, s, w in scores) / total_weight if total_weight > 0 else 50
        
        return FactorScore('options', round(final_score, 1), weight, details)
    
    def _score_sentiment(self, data: Dict, weight: float) -> FactorScore:
        """Score sentiment analysis (0-100)"""
        if not data:
            return FactorScore('sentiment', 50, weight, {'error': 'No data'})
        
        scores = []
        details = {}
        
        # News Sentiment (50%)
        news_sent = data.get('weighted_sentiment', 0)
        news_score = 50 + news_sent * 50  # -1 to 1 -> 0 to 100
        news_score = max(0, min(100, news_score))
        scores.append(('news', news_score, 0.5))
        details['news'] = news_score
        
        # Article Count/Conviction (20%)
        count = data.get('article_count', 0)
        conv_score = 50
        if count > 20: conv_score = 80
        elif count > 10: conv_score = 65
        elif count > 5: conv_score = 55
        scores.append(('conviction', conv_score, 0.2))
        details['conviction'] = conv_score
        
        # Bullish vs Bearish ratio (20%)
        bullish = data.get('bullish_articles', 0)
        bearish = data.get('bearish_articles', 0)
        ratio_score = 50
        if bullish + bearish > 0:
            ratio = bullish / (bullish + bearish)
            ratio_score = 50 + (ratio - 0.5) * 100
        scores.append(('bull_bear_ratio', ratio_score, 0.2))
        details['bull_bear_ratio'] = ratio_score
        
        # Key topics (10%)
        topics = data.get('key_topics', [])
        topic_score = 50
        positive_topics = {'earnings', 'dividend', 'merger_acquisition', 'order_win', 'capacity_expansion'}
        negative_topics = {'regulation', 'investigation'}
        pos_count = sum(1 for t in topics if t in positive_topics)
        neg_count = sum(1 for t in topics if t in negative_topics)
        if pos_count > neg_count: topic_score = 70
        elif neg_count > pos_count: topic_score = 30
        scores.append(('topics', topic_score, 0.1))
        details['topics'] = topic_score
        
        total_weight = sum(w for _, _, w in scores)
        final_score = sum(s * w for _, s, w in scores) / total_weight if total_weight > 0 else 50
        
        return FactorScore('sentiment', round(final_score, 1), weight, details)
    
    def _score_macro(self, data: Dict, weight: float) -> FactorScore:
        """Score macro analysis (0-100)"""
        if not data:
            return FactorScore('macro', 50, weight, {'error': 'No data'})
        
        scores = []
        details = {}
        
        # Interest Rate Trend (30%)
        rate_score = 50
        rate_trend = data.get('rate_trend', 'neutral')
        if rate_trend == 'cutting': rate_score = 75
        elif rate_trend == 'hiking': rate_score = 30
        elif rate_trend == 'pause_after_hike': rate_score = 55
        elif rate_trend == 'pause_after_cut': rate_score = 65
        scores.append(('rates', rate_score, 0.3))
        details['rates'] = rate_score
        
        # Currency (20%)
        fx_score = 50
        usdinr_trend = data.get('usdinr_trend', 'stable')
        if usdinr_trend == 'weakening': fx_score = 70  # INR strengthening
        elif usdinr_trend == 'strengthening': fx_score = 40
        scores.append(('currency', fx_score, 0.2))
        details['currency'] = fx_score
        
        # Global Markets (20%)
        global_score = 50
        spx_trend = data.get('spx_trend', 'neutral')
        if spx_trend == 'bullish': global_score = 75
        elif spx_trend == 'bearish': global_score = 30
        scores.append(('global', global_score, 0.2))
        details['global'] = global_score
        
        # Commodities (15%)
        comm_score = 50
        crude_trend = data.get('crude_trend', 'neutral')
        if crude_trend == 'falling': comm_score = 65  # Good for India
        elif crude_trend == 'rising': comm_score = 40
        scores.append(('commodities', comm_score, 0.15))
        details['commodities'] = comm_score
        
        # Flows (15%)
        flow_score = 50
        fii_trend = data.get('fii_trend', 'neutral')
        if fii_trend == 'inflow': flow_score = 75
        elif fii_trend == 'outflow': flow_score = 30
        scores.append(('flows', flow_score, 0.15))
        details['flows'] = flow_score
        
        total_weight = sum(w for _, _, w in scores)
        final_score = sum(s * w for _, s, w in scores) / total_weight if total_weight > 0 else 50
        
        return FactorScore('macro', round(final_score, 1), weight, details)
    
    def _adjust_weights_for_regime(
        self, 
        base_weights: Dict[str, float], 
        regime: MarketRegime
    ) -> Dict[str, float]:
        """Adjust factor weights based on market regime"""
        adjusted = base_weights.copy()
        
        if regime in [MarketRegime.BULL_TRENDING, MarketRegime.BULL_VOLATILE]:
            # In bull markets, technical and options matter more
            adjusted['technical'] *= 1.1
            adjusted['options'] *= 1.1
            adjusted['fundamental'] *= 0.9
        
        elif regime in [MarketRegime.BEAR_TRENDING, MarketRegime.BEAR_VOLATILE]:
            # In bear markets, fundamental and macro matter more
            adjusted['fundamental'] *= 1.2
            adjusted['macro'] *= 1.2
            adjusted['technical'] *= 0.8
            adjusted['options'] *= 0.9
        
        elif regime == MarketRegime.HIGH_VOLATILITY:
            # High vol: options and sentiment more important
            adjusted['options'] *= 1.2
            adjusted['sentiment'] *= 1.2
            adjusted['technical'] *= 0.9
        
        elif regime == MarketRegime.LOW_VOLATILITY:
            # Low vol: fundamental and macro
            adjusted['fundamental'] *= 1.1
            adjusted['macro'] *= 1.1
        
        # Normalize
        total = sum(adjusted.values())
        return {k: v / total for k, v in adjusted.items()}
    
    def _determine_action(
        self, 
        score: float, 
        factors: Dict[str, FactorScore], 
        regime: MarketRegime
    ) -> tuple:
        """Determine trading action and confidence"""
        
        # Base thresholds
        if score >= 80: action = "STRONG_BUY"
        elif score >= 65: action = "BUY"
        elif score >= 55: action = "HOLD"
        elif score >= 40: action = "SELL"
        elif score >= 25: action = "STRONG_SELL"
        else: action = "STRONG_SELL"
        
        # Regime adjustments
        if regime in [MarketRegime.BEAR_TRENDING, MarketRegime.BEAR_VOLATILE]:
            # More conservative in bear markets
            if action == "BUY": action = "HOLD"
            elif action == "STRONG_BUY": action = "BUY"
        
        # Confidence based on factor agreement
        factor_scores = [f.score for f in factors.values()]
        agreement = 1 - (np.std(factor_scores) / 50)  # 0-1
        confidence = round(0.5 + 0.5 * agreement, 2)
        
        return action, confidence
    
    def _get_key_drivers(self, factors: Dict[str, FactorScore], weights: Dict[str, float]) -> List[str]:
        """Get top contributing factors"""
        contributions = {
            name: factors[name].score * weights.get(name, 0) 
            for name in factors
        }
        sorted_factors = sorted(contributions.items(), key=lambda x: x[1], reverse=True)
        
        drivers = []
        for name, contrib in sorted_factors[:3]:
            factor = factors[name]
            if factor.score >= 70:
                drivers.append(f"{name.title()} bullish ({factor.score:.0f})")
            elif factor.score <= 30:
                drivers.append(f"{name.title()} bearish ({factor.score:.0f})")
        
        return drivers
    
    def _get_risks(self, factors: Dict[str, FactorScore], regime: MarketRegime) -> List[str]:
        """Identify key risks"""
        risks = []
        
        for name, factor in factors.items():
            if factor.score <= 30:
                risks.append(f"Weak {name} ({factor.score:.0f})")
        
        if regime == MarketRegime.HIGH_VOLATILITY:
            risks.append("High volatility regime")
        elif regime in [MarketRegime.BEAR_TRENDING, MarketRegime.BEAR_VOLATILE]:
            risks.append("Bear market regime")
        
        return risks
    
    def _compute_shap(
        self, 
        factors: Dict[str, FactorScore], 
        weights: Dict[str, float], 
        composite: float
    ) -> Dict:
        """SHAP-style feature attribution"""
        base = 50  # Neutral baseline
        attributions = {}
        
        for name, factor in factors.items():
            # Contribution = (factor_score - base) * weight
            contrib = (factor.score - base) * weights.get(name, 0)
            attributions[name] = round(contrib, 2)
        
        # Normalize to sum to composite - base
        total_attr = sum(attributions.values())
        target = composite - base
        
        if total_attr != 0:
            factor = target / total_attr
            attributions = {k: round(v * factor, 2) for k, v in attributions.items()}
        
        return attributions


class MarketRegimeDetector:
    """Detect market regime from technical and macro data"""
    
    def detect(self, technical: Dict, macro: Dict) -> MarketRegime:
        """Detect current market regime"""
        
        # Get key indicators
        trend = technical.get('trend', 'sideways')
        vix = macro.get('vix', 15) if isinstance(macro.get('vix'), (int, float)) else 15
        adx = technical.get('adx', 20)
        
        # Volatility regime
        if vix > 30:
            vol_regime = 'high'
        elif vix < 12:
            vol_regime = 'low'
        else:
            vol_regime = 'normal'
        
        # Trend regime
        if trend in ['strong_uptrend', 'uptrend']:
            trend_regime = 'bull'
        elif trend in ['strong_downtrend', 'downtrend']:
            trend_regime = 'bear'
        else:
            trend_regime = 'sideways'
        
        # Combine
        if trend_regime == 'bull' and vol_regime == 'high':
            return MarketRegime.BULL_VOLATILE
        elif trend_regime == 'bull' and vol_regime == 'low':
            return MarketRegime.BULL_TRENDING
        elif trend_regime == 'bear' and vol_regime == 'high':
            return MarketRegime.BEAR_VOLATILE
        elif trend_regime == 'bear' and vol_regime == 'low':
            return MarketRegime.BEAR_TRENDING
        elif vol_regime == 'high':
            return MarketRegime.HIGH_VOLATILITY
        elif vol_regime == 'low':
            return MarketRegime.LOW_VOLATILITY
        else:
            return MarketRegime.SIDEWAYS


# Convenience function
def compute_composite_score(
    symbol: str,
    timeframe: str,
    technical: Dict,
    fundamental: Dict,
    options: Dict,
    sentiment: Dict,
    macro: Dict
) -> Dict:
    """Compute composite score for a symbol"""
    scorer = CompositeScorer()
    tf = Timeframe(timeframe)
    
    result = scorer.score(symbol, tf, technical, fundamental, options, sentiment, macro)
    
    return {
        'symbol': result.symbol,
        'timeframe': result.timeframe.value,
        'date': result.date.isoformat(),
        'composite_score': result.composite_score,
        'regime': result.regime.value,
        'ranking': result.ranking,
        'action': result.action,
        'confidence': result.confidence,
        'key_drivers': result.key_drivers,
        'risks': result.risks,
        'factor_breakdown': result.factor_breakdown,
        'shap_values': result.shap_values,
        'factors': {
            name: {
                'score': f.score,
                'weight': f.weight,
                'details': f.details
            }
            for name, f in [
                ('technical', result.technical),
                ('fundamental', result.fundamental),
                ('options', result.options),
                ('sentiment', result.sentiment),
                ('macro', result.macro)
            ]
        }
    }