"""
Market Breadth Analysis - Advance/Decline, Sector Rotation, FII/DII Flows, VIX
"""
import logging
from datetime import datetime, date, timedelta
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
from enum import Enum
import statistics

logger = logging.getLogger(__name__)


@dataclass
class BreadthData:
    """Single day breadth data"""
    date: date
    advances: int
    declines: int
    unchanged: int
    new_highs_52w: int
    new_lows_52w: int
    new_highs_20d: int
    new_lows_20d: int
    ad_line: float
    ad_ratio: float
    mcclellan_osc: float
    mcclellan_sum: float
    vix_close: float
    vix_change: float
    fii_net: float
    dii_net: float
    proprietary_net: float


@dataclass
class SectorData:
    """Sector performance data"""
    date: date
    sector: str
    change_pct: float
    advance: int
    decline: int
    fii_net: float
    dii_net: float
    relative_strength: float
    momentum_score: float


@dataclass
class BreadthSignals:
    """Derived signals from breadth analysis"""
    date: date
    # Trend signals
    ad_line_trend: str  # 'rising', 'falling', 'flat'
    ad_line_above_ma: bool
    mcclellan_osc_signal: str  # 'buy', 'sell', 'neutral'
    mcclellan_sum_signal: str
    # Breadth thrust
    breadth_thrust: bool
    # New highs/lows
    new_highs_expanding: bool
    new_lows_contracting: bool
    # VIX signals
    vix_regime: str  # 'complacency', 'normal', 'fear', 'panic'
    vix_term_structure: str  # 'contango', 'backwardation', 'flat'
    # FII/DII
    fii_trend: str
    dii_trend: str
    smart_money_flow: str  # 'inflow', 'outflow', 'neutral'
    # Overall
    market_breadth_score: float  # 0-100
    market_regime: str  # 'bull', 'bear', 'correction', 'recovery'


class MarketBreadthAnalyzer:
    """Analyze market breadth indicators"""
    
    def __init__(self):
        self.history: List[BreadthData] = []
        self.sector_history: Dict[str, List[SectorData]] = {}
    
    def add_breadth_data(self, data: BreadthData) -> None:
        """Add breadth data point"""
        self.history.append(data)
        # Keep last 2 years
        cutoff = data.date - timedelta(days=730)
        self.history = [d for d in self.history if d.date >= cutoff]
    
    def add_sector_data(self, data: SectorData) -> None:
        """Add sector performance data"""
        if data.sector not in self.sector_history:
            self.sector_history[data.sector] = []
        self.sector_history[data.sector].append(data)
        
        cutoff = data.date - timedelta(days=365)
        self.sector_history[data.sector] = [d for d in self.sector_history[data.sector] if d.date >= cutoff]
    
    def compute_signals(self, as_of: date = None) -> BreadthSignals:
        """Compute all breadth signals"""
        if not self.history:
            return self._empty_signals(as_of or date.today())
        
        if as_of is None:
            as_of = self.history[-1].date
        
        # Get recent data
        recent = [d for d in self.history if d.date <= as_of]
        if len(recent) < 20:
            return self._empty_signals(as_of)
        
        latest = recent[-1]
        
        # AD Line Trend
        ad_line_trend = self._compute_trend([d.ad_line for d in recent[-20:]])
        
        # AD Line vs MA
        ad_line_ma = statistics.mean([d.ad_line for d in recent[-50:]]) if len(recent) >= 50 else latest.ad_line
        ad_line_above_ma = latest.ad_line > ad_line_ma
        
        # McClellan Oscillator Signal
        mcclellan_osc_signal = self._mcclellan_osc_signal(recent)
        
        # McClellan Summation Signal
        mcclellan_sum_signal = self._mcclellan_sum_signal(recent)
        
        # Breadth Thrust
        breadth_thrust = self._check_breadth_thrust(recent)
        
        # New Highs/Lows
        new_highs_expanding = self._check_new_highs_expanding(recent)
        new_lows_contracting = self._check_new_lows_contracting(recent)
        
        # VIX Regime
        vix_regime = self._vix_regime(latest.vix_close, recent)
        vix_term_structure = "flat"  # Would need term structure data
        
        # FII/DII Trends
        fii_trend = self._compute_trend([d.fii_net for d in recent[-20:]], is_flow=True)
        dii_trend = self._compute_trend([d.dii_net for d in recent[-20:]], is_flow=True)
        smart_money_flow = self._smart_money_flow(recent)
        
        # Composite Score
        market_breadth_score = self._compute_breadth_score(
            latest, ad_line_trend, ad_line_above_ma,
            mcclellan_osc_signal, breadth_thrust,
            new_highs_expanding, new_lows_contracting,
            vix_regime, smart_money_flow
        )
        
        # Market Regime
        market_regime = self._determine_regime(market_breadth_score, latest, recent)
        
        return BreadthSignals(
            date=as_of,
            ad_line_trend=ad_line_trend,
            ad_line_above_ma=ad_line_above_ma,
            mcclellan_osc_signal=mcclellan_osc_signal,
            mcclellan_sum_signal=mcclellan_sum_signal,
            breadth_thrust=breadth_thrust,
            new_highs_expanding=new_highs_expanding,
            new_lows_contracting=new_lows_contracting,
            vix_regime=vix_regime,
            vix_term_structure=vix_term_structure,
            fii_trend=fii_trend,
            dii_trend=dii_trend,
            smart_money_flow=smart_money_flow,
            market_breadth_score=market_breadth_score,
            market_regime=market_regime
        )
    
    def _compute_trend(self, values: List[float], is_flow: bool = False) -> str:
        """Determine trend direction"""
        if len(values) < 5:
            return 'flat'
        
        # Linear regression slope
        n = len(values)
        x = list(range(n))
        x_mean = sum(x) / n
        y_mean = sum(values) / n
        
        numerator = sum((x[i] - x_mean) * (values[i] - y_mean) for i in range(n))
        denominator = sum((x[i] - x_mean) ** 2 for i in range(n))
        
        if denominator == 0:
            return 'flat'
        
        slope = numerator / denominator
        
        if is_flow:
            # For flows, look at cumulative
            cumulative = sum(values[-5:])
            if cumulative > 1000: return 'strong_inflow'
            elif cumulative > 0: return 'inflow'
            elif cumulative < -1000: return 'strong_outflow'
            elif cumulative < 0: return 'outflow'
            return 'neutral'
        
        if slope > 0.01: return 'rising'
        elif slope < -0.01: return 'falling'
        return 'flat'
    
    def _mcclellan_osc_signal(self, recent: List[BreadthData]) -> str:
        """McClellan Oscillator signal"""
        if len(recent) < 2:
            return 'neutral'
        
        osc = recent[-1].mcclellan_osc
        prev_osc = recent[-2].mcclellan_osc
        
        if osc > 100 and prev_osc <= 100:
            return 'buy'
        elif osc < -100 and prev_osc >= -100:
            return 'sell'
        elif osc > 0 and osc > prev_osc:
            return 'bullish'
        elif osc < 0 and osc < prev_osc:
            return 'bearish'
        return 'neutral'
    
    def _mcclellan_sum_signal(self, recent: List[BreadthData]) -> str:
        """McClellan Summation Index signal"""
        if len(recent) < 2:
            return 'neutral'
        
        summ = recent[-1].mcclellan_sum
        prev_summ = recent[-2].mcclellan_sum
        
        if summ > 1000 and summ > prev_summ:
            return 'bullish'
        elif summ < -1000 and summ < prev_summ:
            return 'bearish'
        elif summ > prev_summ:
            return 'improving'
        elif summ < prev_summ:
            return 'deteriorating'
        return 'neutral'
    
    def _check_breadth_thrust(self, recent: List[BreadthData]) -> bool:
        """Check for Zweig Breadth Thrust (10-day AD ratio > 1.97 from oversold)"""
        if len(recent) < 10:
            return False
        
        # Check if 10-day advance/decline ratio > 1.97
        last_10 = recent[-10:]
        total_advances = sum(d.advances for d in last_10)
        total_declines = sum(d.declines for d in last_10)
        
        if total_declines == 0:
            return False
        
        ratio = total_advances / total_declines
        return ratio > 1.97
    
    def _check_new_highs_expanding(self, recent: List[BreadthData]) -> bool:
        """Check if new highs are expanding"""
        if len(recent) < 20:
            return False
        
        recent_highs = [d.new_highs_52w for d in recent[-20:]]
        return self._compute_trend(recent_highs) == 'rising'
    
    def _check_new_lows_contracting(self, recent: List[BreadthData]) -> bool:
        """Check if new lows are contracting"""
        if len(recent) < 20:
            return False
        
        recent_lows = [d.new_lows_52w for d in recent[-20:]]
        return self._compute_trend(recent_lows) == 'falling'
    
    def _vix_regime(self, vix: float, recent: List[BreadthData]) -> str:
        """Determine VIX regime"""
        if vix < 12:
            return 'complacency'
        elif vix < 20:
            return 'normal'
        elif vix < 30:
            return 'fear'
        else:
            return 'panic'
    
    def _smart_money_flow(self, recent: List[BreadthData]) -> str:
        """Determine smart money flow (FII + DII + Proprietary)"""
        if len(recent) < 10:
            return 'neutral'
        
        last_10 = recent[-10:]
        total_flow = sum(d.fii_net + d.dii_net + d.proprietary_net for d in last_10)
        
        if total_flow > 5000:  # 5000 crores
            return 'strong_inflow'
        elif total_flow > 1000:
            return 'inflow'
        elif total_flow < -5000:
            return 'strong_outflow'
        elif total_flow < -1000:
            return 'outflow'
        return 'neutral'
    
    def _compute_breadth_score(
        self, latest: BreadthData,
        ad_line_trend: str, ad_line_above_ma: bool,
        mcclellan_osc_signal: str, breadth_thrust: bool,
        new_highs_expanding: bool, new_lows_contracting: bool,
        vix_regime: str, smart_money_flow: str
    ) -> float:
        """Compute composite breadth score (0-100)"""
        score = 50  # Base
        
        # AD Line (20 pts)
        if ad_line_trend == 'rising': score += 10
        elif ad_line_trend == 'falling': score -= 10
        if ad_line_above_ma: score += 10
        else: score -= 10
        
        # McClellan (15 pts)
        if mcclellan_osc_signal == 'buy': score += 15
        elif mcclellan_osc_signal == 'sell': score -= 15
        elif mcclellan_osc_signal == 'bullish': score += 8
        elif mcclellan_osc_signal == 'bearish': score -= 8
        
        # Breadth Thrust (15 pts)
        if breadth_thrust: score += 15
        
        # New Highs/Lows (15 pts)
        if new_highs_expanding: score += 8
        if new_lows_contracting: score += 7
        
        # VIX (15 pts)
        vix_scores = {'complacency': 10, 'normal': 5, 'fear': -5, 'panic': -10}
        score += vix_scores.get(vix_regime, 0)
        
        # Smart Money (20 pts)
        flow_scores = {
            'strong_inflow': 20, 'inflow': 10, 'neutral': 0,
            'outflow': -10, 'strong_outflow': -20
        }
        score += flow_scores.get(smart_money_flow, 0)
        
        return max(0, min(100, score))
    
    def _determine_regime(self, score: float, latest: BreadthData, recent: List[BreadthData]) -> str:
        """Determine market regime"""
        if score >= 75:
            return 'bull'
        elif score >= 60:
            return 'recovery'
        elif score >= 40:
            return 'neutral'
        elif score >= 25:
            return 'correction'
        else:
            return 'bear'
    
    def _empty_signals(self, as_of: date) -> BreadthSignals:
        return BreadthSignals(
            date=as_of,
            ad_line_trend='unknown',
            ad_line_above_ma=False,
            mcclellan_osc_signal='neutral',
            mcclellan_sum_signal='neutral',
            breadth_thrust=False,
            new_highs_expanding=False,
            new_lows_contracting=False,
            vix_regime='unknown',
            vix_term_structure='unknown',
            fii_trend='unknown',
            dii_trend='unknown',
            smart_money_flow='neutral',
            market_breadth_score=50,
            market_regime='unknown'
        )
    
    def analyze_sector_rotation(self, as_of: date = None) -> Dict[str, Any]:
        """Analyze sector rotation and momentum"""
        if as_of is None:
            as_of = date.today()
        
        results = {}
        
        for sector, data_list in self.sector_history.items():
            recent = [d for d in data_list if d.date <= as_of][-20:]
            if len(recent) < 5:
                continue
            
            latest = recent[-1]
            
            # Momentum
            momentum = self._compute_trend([d.change_pct for d in recent])
            
            # Relative strength vs market (simplified)
            rs = latest.relative_strength
            
            # FII/DII interest
            fii_interest = sum(d.fii_net for d in recent[-5:])
            dii_interest = sum(d.dii_net for d in recent[-5:])
            
            results[sector] = {
                'latest_change': latest.change_pct,
                'momentum': momentum,
                'relative_strength': rs,
                'fii_flow_5d': fii_interest,
                'dii_flow_5d': dii_interest,
                'advance_decline': f"{latest.advance}:{latest.decline}"
            }
        
        # Rank sectors
        ranked = sorted(results.items(), key=lambda x: x[1]['relative_strength'], reverse=True)
        
        return {
            'sectors': results,
            'ranked': [s[0] for s in ranked],
            'top_3': [s[0] for s in ranked[:3]],
            'bottom_3': [s[0] for s in ranked[-3:]],
            'as_of': as_of.isoformat()
        }
    
    def get_market_pulse(self, as_of: date = None) -> Dict[str, Any]:
        """Get comprehensive market pulse"""
        signals = self.compute_signals(as_of)
        sector_analysis = self.analyze_sector_rotation(as_of)
        
        latest = self.history[-1] if self.history else None
        
        return {
            'date': (as_of or date.today()).isoformat(),
            'breadth_signals': {
                'ad_line_trend': signals.ad_line_trend,
                'ad_line_above_ma': signals.ad_line_above_ma,
                'mcclellan_osc': signals.mcclellan_osc_signal,
                'mcclellan_sum': signals.mcclellan_sum_signal,
                'breadth_thrust': signals.breadth_thrust,
                'new_highs_expanding': signals.new_highs_expanding,
                'new_lows_contracting': signals.new_lows_contracting,
                'vix_regime': signals.vix_regime,
                'fii_trend': signals.fii_trend,
                'dii_trend': signals.dii_trend,
                'smart_money_flow': signals.smart_money_flow,
            },
            'breadth_score': signals.market_breadth_score,
            'market_regime': signals.market_regime,
            'sector_rotation': sector_analysis,
            'latest_data': {
                'advances': latest.advances if latest else 0,
                'declines': latest.declines if latest else 0,
                'ad_ratio': latest.ad_ratio if latest else 0,
                'vix': latest.vix_close if latest else 0,
                'fii_net': latest.fii_net if latest else 0,
                'dii_net': latest.dii_net if latest else 0,
            } if latest else {}
        }


# Convenience function
def analyze_breadth(breadth_history: List[Dict], sector_history: Dict[str, List[Dict]] = None) -> Dict:
    """Analyze market breadth from historical data"""
    analyzer = MarketBreadthAnalyzer()
    
    for b in breadth_history:
        analyzer.add_breadth_data(BreadthData(
            date=b['date'] if isinstance(b['date'], date) else datetime.fromisoformat(b['date']).date(),
            advances=b['advances'],
            declines=b['declines'],
            unchanged=b.get('unchanged', 0),
            new_highs_52w=b.get('new_highs_52w', 0),
            new_lows_52w=b.get('new_lows_52w', 0),
            new_highs_20d=b.get('new_highs_20d', 0),
            new_lows_20d=b.get('new_lows_20d', 0),
            ad_line=b.get('ad_line', 0),
            ad_ratio=b.get('ad_ratio', 0),
            mcclellan_osc=b.get('mcclellan_osc', 0),
            mcclellan_sum=b.get('mcclellan_sum', 0),
            vix_close=b.get('vix_close', 0),
            vix_change=b.get('vix_change', 0),
            fii_net=b.get('fii_net', 0),
            dii_net=b.get('dii_net', 0),
            proprietary_net=b.get('proprietary_net', 0)
        ))
    
    if sector_history:
        for sector, data_list in sector_history.items():
            for d in data_list:
                analyzer.add_sector_data(SectorData(
                    date=d['date'] if isinstance(d['date'], date) else datetime.fromisoformat(d['date']).date(),
                    sector=sector,
                    change_pct=d['change_pct'],
                    advance=d['advance'],
                    decline=d['decline'],
                    fii_net=d.get('fii_net', 0),
                    dii_net=d.get('dii_net', 0),
                    relative_strength=d.get('relative_strength', 0),
                    momentum_score=d.get('momentum_score', 0)
                ))
    
    return analyzer.get_market_pulse()