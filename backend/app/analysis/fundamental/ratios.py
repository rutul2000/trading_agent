"""
Fundamental Analysis - Financial Ratios & Valuation
"""
import logging
from datetime import datetime, date
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
from enum import Enum
import math

logger = logging.getLogger(__name__)


class Rating(Enum):
    STRONG_BUY = "strong_buy"
    BUY = "buy"
    HOLD = "hold"
    SELL = "sell"
    STRONG_SELL = "strong_sell"


@dataclass
class FinancialRatios:
    """Key financial ratios"""
    # Valuation
    pe_ratio: Optional[float] = None
    pb_ratio: Optional[float] = None
    peg_ratio: Optional[float] = None
    ps_ratio: Optional[float] = None
    ev_ebitda: Optional[float] = None
    ev_revenue: Optional[float] = None
    
    # Profitability
    roe: Optional[float] = None
    roce: Optional[float] = None
    roa: Optional[float] = None
    net_margin: Optional[float] = None
    operating_margin: Optional[float] = None
    gross_margin: Optional[float] = None
    
    # Leverage
    debt_equity: Optional[float] = None
    debt_ebitda: Optional[float] = None
    interest_coverage: Optional[float] = None
    current_ratio: Optional[float] = None
    quick_ratio: Optional[float] = None
    
    # Efficiency
    asset_turnover: Optional[float] = None
    inventory_turnover: Optional[float] = None
    receivables_turnover: Optional[float] = None
    
    # Growth
    revenue_growth_yoy: Optional[float] = None
    revenue_growth_qoq: Optional[float] = None
    earnings_growth_yoy: Optional[float] = None
    earnings_growth_qoq: Optional[float] = None
    
    # Returns
    dividend_yield: Optional[float] = None
    payout_ratio: Optional[float] = None
    fcf_yield: Optional[float] = None
    
    # Ownership
    promoter_holding: Optional[float] = None
    fii_holding: Optional[float] = None
    dii_holding: Optional[float] = None
    
    # Quality Scores
    piotroski_f_score: Optional[int] = None
    altman_z_score: Optional[float] = None
    beneish_m_score: Optional[float] = None
    
    def to_dict(self) -> Dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class ValuationResult:
    """Valuation analysis result"""
    method: str
    fair_value: float
    current_price: float
    upside_pct: float
    rating: Rating
    confidence: float  # 0-1
    assumptions: Dict
    details: Dict


@dataclass
class FundamentalScore:
    """Composite fundamental score"""
    symbol: str
    valuation_score: float  # 0-100
    quality_score: float
    growth_score: float
    financial_health_score: float
    composite_score: float
    rating: Rating
    details: Dict


class FundamentalAnalyzer:
    """Analyze fundamental data and compute scores"""
    
    def __init__(self):
        self.industry_benchmarks = self._load_industry_benchmarks()
    
    def _load_industry_benchmarks(self) -> Dict:
        """Load industry-specific benchmarks"""
        # Simplified benchmarks - in production, load from database
        return {
            'default': {
                'pe_ratio': {'good': 15, 'fair': 25, 'poor': 40},
                'pb_ratio': {'good': 1.5, 'fair': 3, 'poor': 5},
                'roe': {'good': 20, 'fair': 12, 'poor': 8},
                'roce': {'good': 20, 'fair': 15, 'poor': 10},
                'debt_equity': {'good': 0.3, 'fair': 0.8, 'poor': 1.5},
                'current_ratio': {'good': 2, 'fair': 1.2, 'poor': 0.8},
                'interest_coverage': {'good': 5, 'fair': 3, 'poor': 1.5},
                'dividend_yield': {'good': 2, 'fair': 1, 'poor': 0.5},
            },
            'banking': {
                'pe_ratio': {'good': 10, 'fair': 15, 'poor': 20},
                'pb_ratio': {'good': 1, 'fair': 1.5, 'poor': 2.5},
                'roe': {'good': 18, 'fair': 14, 'poor': 10},
            },
            'it': {
                'pe_ratio': {'good': 20, 'fair': 30, 'poor': 45},
                'pb_ratio': {'good': 3, 'fair': 5, 'poor': 8},
                'roe': {'good': 25, 'fair': 20, 'poor': 15},
            },
            'fmcg': {
                'pe_ratio': {'good': 25, 'fair': 40, 'poor': 60},
                'pb_ratio': {'good': 5, 'fair': 10, 'poor': 15},
                'roe': {'good': 30, 'fair': 20, 'poor': 15},
            }
        }
    
    def compute_ratios(self, fundamentals: Dict) -> FinancialRatios:
        """Compute all financial ratios from fundamental data"""
        ratios = FinancialRatios()
        
        # Extract data
        revenue = fundamentals.get('revenue')
        ebitda = fundamentals.get('ebitda')
        pat = fundamentals.get('pat')
        eps = fundamentals.get('eps')
        equity = fundamentals.get('equity')
        total_assets = fundamentals.get('total_assets')
        total_debt = fundamentals.get('total_debt')
        current_assets = fundamentals.get('current_assets')
        current_liabilities = fundamentals.get('current_liabilities')
        inventory = fundamentals.get('inventory')
        receivables = fundamentals.get('receivables')
        interest_expense = fundamentals.get('interest_expense')
        operating_income = fundamentals.get('operating_income')
        gross_profit = fundamentals.get('gross_profit')
        fcf = fundamentals.get('fcf')
        dividends = fundamentals.get('dividends')
        shares_outstanding = fundamentals.get('shares_outstanding')
        book_value_per_share = fundamentals.get('book_value_per_share')
        market_cap = fundamentals.get('market_cap')
        enterprise_value = fundamentals.get('enterprise_value')
        current_price = fundamentals.get('current_price')
        
        # Valuation Ratios
        if current_price and eps and eps > 0:
            ratios.pe_ratio = current_price / eps
        
        if current_price and book_value_per_share and book_value_per_share > 0:
            ratios.pb_ratio = current_price / book_value_per_share
        
        if ratios.pe_ratio and fundamentals.get('earnings_growth_yoy'):
            growth = fundamentals['earnings_growth_yoy']
            if growth > 0:
                ratios.peg_ratio = ratios.pe_ratio / growth
        
        if current_price and revenue and shares_outstanding:
            ratios.ps_ratio = market_cap / revenue if market_cap else (current_price * shares_outstanding) / revenue
        
        if enterprise_value and ebitda and ebitda > 0:
            ratios.ev_ebitda = enterprise_value / ebitda
        
        if enterprise_value and revenue and revenue > 0:
            ratios.ev_revenue = enterprise_value / revenue
        
        # Profitability
        if pat and equity and equity > 0:
            ratios.roe = (pat / equity) * 100
        
        if operating_income and total_assets and total_assets > 0:
            # ROCE approximation: EBIT / (Total Assets - Current Liabilities)
            capital_employed = total_assets - current_liabilities
            if capital_employed > 0:
                ratios.roce = (operating_income / capital_employed) * 100
        
        if pat and total_assets and total_assets > 0:
            ratios.roa = (pat / total_assets) * 100
        
        if pat and revenue and revenue > 0:
            ratios.net_margin = (pat / revenue) * 100
        
        if operating_income and revenue and revenue > 0:
            ratios.operating_margin = (operating_income / revenue) * 100
        
        if gross_profit and revenue and revenue > 0:
            ratios.gross_margin = (gross_profit / revenue) * 100
        
        # Leverage
        if total_debt and equity and equity > 0:
            ratios.debt_equity = total_debt / equity
        
        if total_debt and ebitda and ebitda > 0:
            ratios.debt_ebitda = total_debt / ebitda
        
        if operating_income and interest_expense and interest_expense > 0:
            ratios.interest_coverage = operating_income / interest_expense
        
        if current_assets and current_liabilities and current_liabilities > 0:
            ratios.current_ratio = current_assets / current_liabilities
        
        if current_assets and inventory and current_liabilities and current_liabilities > 0:
            ratios.quick_ratio = (current_assets - inventory) / current_liabilities
        
        # Efficiency
        if revenue and total_assets and total_assets > 0:
            ratios.asset_turnover = revenue / total_assets
        
        if revenue and inventory and inventory > 0:
            ratios.inventory_turnover = revenue / inventory
        
        if revenue and receivables and receivables > 0:
            ratios.receivables_turnover = revenue / receivables
        
        # Growth (these come from fundamental data directly)
        ratios.revenue_growth_yoy = fundamentals.get('revenue_growth_yoy')
        ratios.revenue_growth_qoq = fundamentals.get('revenue_growth_qoq')
        ratios.earnings_growth_yoy = fundamentals.get('earnings_growth_yoy')
        ratios.earnings_growth_qoq = fundamentals.get('earnings_growth_qoq')
        
        # Returns
        if dividends and current_price and current_price > 0:
            ratios.dividend_yield = (dividends / current_price) * 100
        
        if dividends and pat and pat > 0:
            ratios.payout_ratio = (dividends / pat) * 100
        
        if fcf and market_cap and market_cap > 0:
            ratios.fcf_yield = (fcf / market_cap) * 100
        
        # Ownership
        ratios.promoter_holding = fundamentals.get('promoter_holding')
        ratios.fii_holding = fundamentals.get('fii_holding')
        ratios.dii_holding = fundamentals.get('dii_holding')
        
        # Quality Scores
        ratios.piotroski_f_score = self._compute_piotroski_f_score(fundamentals)
        ratios.altman_z_score = self._compute_altman_z_score(fundamentals)
        ratios.beneish_m_score = self._compute_beneish_m_score(fundamentals)
        
        return ratios
    
    def _compute_piotroski_f_score(self, f: Dict) -> Optional[int]:
        """Compute Piotroski F-Score (0-9)"""
        score = 0
        try:
            # Profitability (4 points)
            if f.get('pat', 0) > 0: score += 1  # Positive ROA
            if f.get('operating_cash_flow', 0) > 0: score += 1  # Positive CFO
            if f.get('pat', 0) > f.get('prev_pat', 0): score += 1  # ROA improvement
            if f.get('operating_cash_flow', 0) > f.get('pat', 0): score += 1  # CFO > ROA (accruals)
            
            # Leverage/Liquidity (3 points)
            if f.get('total_debt', 0) < f.get('prev_total_debt', 0): score += 1  # Lower leverage
            if f.get('current_ratio', 0) > f.get('prev_current_ratio', 0): score += 1  # Better liquidity
            if f.get('shares_outstanding', 0) <= f.get('prev_shares_outstanding', 0): score += 1  # No dilution
            
            # Operating Efficiency (2 points)
            if f.get('gross_margin', 0) > f.get('prev_gross_margin', 0): score += 1  # Better margin
            if f.get('asset_turnover', 0) > f.get('prev_asset_turnover', 0): score += 1  # Better turnover
            
            return score
        except Exception:
            return None
    
    def _compute_altman_z_score(self, f: Dict) -> Optional[float]:
        """Compute Altman Z-Score for bankruptcy prediction"""
        try:
            total_assets = f.get('total_assets', 0)
            if total_assets == 0:
                return None
            
            working_capital = f.get('current_assets', 0) - f.get('current_liabilities', 0)
            retained_earnings = f.get('retained_earnings', 0)
            ebit = f.get('operating_income', 0)
            market_equity = f.get('market_cap', 0)
            sales = f.get('revenue', 0)
            total_liabilities = f.get('total_liabilities', 0)
            
            # Z = 1.2*X1 + 1.4*X2 + 3.3*X3 + 0.6*X4 + 1.0*X5
            x1 = working_capital / total_assets
            x2 = retained_earnings / total_assets
            x3 = ebit / total_assets
            x4 = market_equity / total_liabilities if total_liabilities > 0 else 0
            x5 = sales / total_assets
            
            z = 1.2*x1 + 1.4*x2 + 3.3*x3 + 0.6*x4 + 1.0*x5
            return round(z, 2)
        except Exception:
            return None
    
    def _compute_beneish_m_score(self, f: Dict) -> Optional[float]:
        """Compute Beneish M-Score for earnings manipulation detection"""
        try:
            # Simplified version - needs 8 variables
            dsri = (f.get('receivables', 0) / f.get('revenue', 1)) / (f.get('prev_receivables', 1) / f.get('prev_revenue', 1))
            gmi = f.get('prev_gross_margin', 1) / f.get('gross_margin', 1)
            aqi = (1 - (f.get('current_assets', 0) + f.get('net_fixed_assets', 0)) / f.get('total_assets', 1)) / \
                  (1 - (f.get('prev_current_assets', 0) + f.get('prev_net_fixed_assets', 0)) / f.get('prev_total_assets', 1))
            sgi = f.get('revenue', 1) / f.get('prev_revenue', 1)
            depi = (f.get('prev_depreciation', 0) / (f.get('prev_depreciation', 0) + f.get('prev_net_fixed_assets', 1))) / \
                   (f.get('depreciation', 0) / (f.get('depreciation', 0) + f.get('net_fixed_assets', 1)))
            sgai = (f.get('sga_expense', 0) / f.get('revenue', 1)) / (f.get('prev_sga_expense', 0) / f.get('prev_revenue', 1))
            lvgi = (f.get('total_liabilities', 0) / f.get('total_assets', 1)) / (f.get('prev_total_liabilities', 0) / f.get('prev_total_assets', 1))
            tata = (f.get('pat', 0) - f.get('operating_cash_flow', 0)) / f.get('total_assets', 1)
            
            m_score = (-4.84 + 0.92*dsri + 0.528*gmi + 0.404*aqi + 0.892*sgi + 
                       0.115*depi - 0.172*sgai + 4.679*tata - 0.327*lvgi)
            
            return round(m_score, 2)
        except Exception:
            return None
    
    def score_ratios(self, ratios: FinancialRatios, industry: str = 'default') -> FundamentalScore:
        """Score fundamental ratios"""
        benchmarks = self.industry_benchmarks.get(industry, self.industry_benchmarks['default'])
        
        scores = {}
        
        # Valuation Score (lower is better for PE, PB, etc.)
        val_scores = []
        if ratios.pe_ratio:
            b = benchmarks['pe_ratio']
            if ratios.pe_ratio <= b['good']: val_scores.append(100)
            elif ratios.pe_ratio <= b['fair']: val_scores.append(60)
            elif ratios.pe_ratio <= b['poor']: val_scores.append(30)
            else: val_scores.append(10)
        
        if ratios.pb_ratio:
            b = benchmarks['pb_ratio']
            if ratios.pb_ratio <= b['good']: val_scores.append(100)
            elif ratios.pb_ratio <= b['fair']: val_scores.append(60)
            elif ratios.pb_ratio <= b['poor']: val_scores.append(30)
            else: val_scores.append(10)
        
        if ratios.ev_ebitda:
            # EV/EBITDA: <10 good, 10-15 fair, >15 poor
            if ratios.ev_ebitda <= 10: val_scores.append(100)
            elif ratios.ev_ebitda <= 15: val_scores.append(60)
            elif ratios.ev_ebitda <= 20: val_scores.append(30)
            else: val_scores.append(10)
        
        scores['valuation'] = sum(val_scores) / len(val_scores) if val_scores else 50
        
        # Quality Score
        qual_scores = []
        if ratios.roe:
            b = benchmarks['roe']
            if ratios.roe >= b['good']: qual_scores.append(100)
            elif ratios.roe >= b['fair']: qual_scores.append(60)
            elif ratios.roe >= b['poor']: qual_scores.append(30)
            else: qual_scores.append(10)
        
        if ratios.roce:
            b = benchmarks['roce']
            if ratios.roce >= b['good']: qual_scores.append(100)
            elif ratios.roce >= b['fair']: qual_scores.append(60)
            elif ratios.roce >= b['poor']: qual_scores.append(30)
            else: qual_scores.append(10)
        
        if ratios.piotroski_f_score is not None:
            # F-Score: 8-9 excellent, 6-7 good, 4-5 average, <4 poor
            f = ratios.piotroski_f_score
            if f >= 8: qual_scores.append(100)
            elif f >= 6: qual_scores.append(75)
            elif f >= 4: qual_scores.append(50)
            else: qual_scores.append(20)
        
        if ratios.altman_z_score is not None:
            z = ratios.altman_z_score
            if z > 3: qual_scores.append(100)      # Safe zone
            elif z > 1.8: qual_scores.append(60)   # Grey zone
            else: qual_scores.append(20)            # Distress zone
        
        scores['quality'] = sum(qual_scores) / len(qual_scores) if qual_scores else 50
        
        # Growth Score
        growth_scores = []
        if ratios.revenue_growth_yoy:
            if ratios.revenue_growth_yoy >= 20: growth_scores.append(100)
            elif ratios.revenue_growth_yoy >= 10: growth_scores.append(75)
            elif ratios.revenue_growth_yoy >= 5: growth_scores.append(50)
            elif ratios.revenue_growth_yoy >= 0: growth_scores.append(30)
            else: growth_scores.append(10)
        
        if ratios.earnings_growth_yoy:
            if ratios.earnings_growth_yoy >= 20: growth_scores.append(100)
            elif ratios.earnings_growth_yoy >= 10: growth_scores.append(75)
            elif ratios.earnings_growth_yoy >= 5: growth_scores.append(50)
            elif ratios.earnings_growth_yoy >= 0: growth_scores.append(30)
            else: growth_scores.append(10)
        
        scores['growth'] = sum(growth_scores) / len(growth_scores) if growth_scores else 50
        
        # Financial Health Score
        health_scores = []
        if ratios.debt_equity is not None:
            b = benchmarks['debt_equity']
            if ratios.debt_equity <= b['good']: health_scores.append(100)
            elif ratios.debt_equity <= b['fair']: health_scores.append(60)
            elif ratios.debt_equity <= b['poor']: health_scores.append(30)
            else: health_scores.append(10)
        
        if ratios.current_ratio:
            b = benchmarks['current_ratio']
            if ratios.current_ratio >= b['good']: health_scores.append(100)
            elif ratios.current_ratio >= b['fair']: health_scores.append(60)
            elif ratios.current_ratio >= b['poor']: health_scores.append(30)
            else: health_scores.append(10)
        
        if ratios.interest_coverage:
            b = benchmarks['interest_coverage']
            if ratios.interest_coverage >= b['good']: health_scores.append(100)
            elif ratios.interest_coverage >= b['fair']: health_scores.append(60)
            elif ratios.interest_coverage >= b['poor']: health_scores.append(30)
            else: health_scores.append(10)
        
        scores['financial_health'] = sum(health_scores) / len(health_scores) if health_scores else 50
        
        # Composite Score (weighted)
        weights = {
            'valuation': 0.25,
            'quality': 0.35,
            'growth': 0.25,
            'financial_health': 0.15
        }
        
        composite = sum(scores[k] * weights[k] for k in weights)
        
        # Rating
        if composite >= 80: rating = Rating.STRONG_BUY
        elif composite >= 65: rating = Rating.BUY
        elif composite >= 50: rating = Rating.HOLD
        elif composite >= 35: rating = Rating.SELL
        else: rating = Rating.STRONG_SELL
        
        return FundamentalScore(
            symbol=ratios.__dict__.get('symbol', ''),
            valuation_score=scores['valuation'],
            quality_score=scores['quality'],
            growth_score=scores['growth'],
            financial_health_score=scores['financial_health'],
            composite_score=round(composite, 1),
            rating=rating,
            details={
                'sub_scores': scores,
                'ratios': ratios.to_dict()
            }
        )
    
    def dcf_valuation(self, fundamentals: Dict, assumptions: Dict = None) -> ValuationResult:
        """Discounted Cash Flow valuation"""
        default_assumptions = {
            'growth_rate_y1_5': 0.15,      # 15% for years 1-5
            'growth_rate_y6_10': 0.10,     # 10% for years 6-10
            'terminal_growth': 0.04,       # 4% terminal
            'wacc': 0.12,                  # 12% discount rate
            'projection_years': 10
        }
        
        if assumptions:
            default_assumptions.update(assumptions)
        
        fcf = fundamentals.get('fcf', 0)
        if fcf <= 0:
            return ValuationResult(
                method='DCF', fair_value=0, current_price=fundamentals.get('current_price', 0),
                upside_pct=0, rating=Rating.HOLD, confidence=0,
                assumptions=default_assumptions, details={'error': 'Negative/zero FCF'}
            )
        
        # Project FCF
        fcf_projections = []
        current_fcf = fcf
        
        for year in range(1, default_assumptions['projection_years'] + 1):
            if year <= 5:
                growth = default_assumptions['growth_rate_y1_5']
            else:
                growth = default_assumptions['growth_rate_y6_10']
            
            current_fcf = current_fcf * (1 + growth)
            fcf_projections.append(current_fcf)
        
        # Discount FCFs
        wacc = default_assumptions['wacc']
        pv_fcf = sum(fcf / (1 + wacc) ** (i + 1) for i, fcf in enumerate(fcf_projections))
        
        # Terminal value
        terminal_fcf = fcf_projections[-1] * (1 + default_assumptions['terminal_growth'])
        terminal_value = terminal_fcf / (wacc - default_assumptions['terminal_growth'])
        pv_terminal = terminal_value / (1 + wacc) ** default_assumptions['projection_years']
        
        # Enterprise value
        enterprise_value = pv_fcf + pv_terminal
        
        # Adjust for net debt/cash
        net_debt = fundamentals.get('total_debt', 0) - fundamentals.get('cash', 0)
        equity_value = enterprise_value - net_debt
        
        shares = fundamentals.get('shares_outstanding', 1)
        fair_value = equity_value / shares if shares > 0 else 0
        
        current_price = fundamentals.get('current_price', 0)
        upside_pct = ((fair_value - current_price) / current_price * 100) if current_price > 0 else 0
        
        if upside_pct > 30: rating = Rating.STRONG_BUY
        elif upside_pct > 15: rating = Rating.BUY
        elif upside_pct > -10: rating = Rating.HOLD
        elif upside_pct > -25: rating = Rating.SELL
        else: rating = Rating.STRONG_SELL
        
        return ValuationResult(
            method='DCF',
            fair_value=round(fair_value, 2),
            current_price=current_price,
            upside_pct=round(upside_pct, 1),
            rating=rating,
            confidence=0.7,
            assumptions=default_assumptions,
            details={
                'pv_fcf': round(pv_fcf, 2),
                'pv_terminal': round(pv_terminal, 2),
                'enterprise_value': round(enterprise_value, 2),
                'equity_value': round(equity_value, 2),
                'net_debt': net_debt
            }
        )
    
    def relative_valuation(self, fundamentals: Dict, peers: List[Dict]) -> ValuationResult:
        """Relative valuation using peer multiples"""
        if not peers:
            return ValuationResult(
                method='Relative', fair_value=0, current_price=fundamentals.get('current_price', 0),
                upside_pct=0, rating=Rating.HOLD, confidence=0,
                assumptions={}, details={'error': 'No peers provided'}
            )
        
        # Calculate peer median multiples
        peer_pe = [p.get('pe_ratio') for p in peers if p.get('pe_ratio')]
        peer_pb = [p.get('pb_ratio') for p in peers if p.get('pb_ratio')]
        peer_ev_ebitda = [p.get('ev_ebitda') for p in peers if p.get('ev_ebitda')]
        peer_ps = [p.get('ps_ratio') for p in peers if p.get('ps_ratio')]
        
        def median(lst):
            if not lst: return None
            sorted_lst = sorted(lst)
            n = len(sorted_lst)
            return sorted_lst[n//2] if n % 2 else (sorted_lst[n//2-1] + sorted_lst[n//2]) / 2
        
        med_pe = median(peer_pe)
        med_pb = median(peer_pb)
        med_ev_ebitda = median(peer_ev_ebitda)
        med_ps = median(peer_ps)
        
        # Apply to company
        eps = fundamentals.get('eps', 0)
        book_value = fundamentals.get('book_value_per_share', 0)
        ebitda = fundamentals.get('ebitda', 0)
        revenue = fundamentals.get('revenue', 0)
        shares = fundamentals.get('shares_outstanding', 1)
        
        valuations = []
        if med_pe and eps > 0:
            valuations.append(med_pe * eps)
        if med_pb and book_value > 0:
            valuations.append(med_pb * book_value)
        if med_ev_ebitda and ebitda > 0:
            ev = med_ev_ebitda * ebitda
            net_debt = fundamentals.get('total_debt', 0) - fundamentals.get('cash', 0)
            equity = ev - net_debt
            valuations.append(equity / shares if shares > 0 else 0)
        if med_ps and revenue > 0:
            mcap = med_ps * revenue
            net_debt = fundamentals.get('total_debt', 0) - fundamentals.get('cash', 0)
            equity = mcap - net_debt
            valuations.append(equity / shares if shares > 0 else 0)
        
        if not valuations:
            return ValuationResult(
                method='Relative', fair_value=0, current_price=fundamentals.get('current_price', 0),
                upside_pct=0, rating=Rating.HOLD, confidence=0,
                assumptions={}, details={'error': 'Insufficient data'}
            )
        
        fair_value = sum(valuations) / len(valuations)
        current_price = fundamentals.get('current_price', 0)
        upside_pct = ((fair_value - current_price) / current_price * 100) if current_price > 0 else 0
        
        if upside_pct > 20: rating = Rating.STRONG_BUY
        elif upside_pct > 10: rating = Rating.BUY
        elif upside_pct > -5: rating = Rating.HOLD
        elif upside_pct > -15: rating = Rating.SELL
        else: rating = Rating.STRONG_SELL
        
        return ValuationResult(
            method='Relative',
            fair_value=round(fair_value, 2),
            current_price=current_price,
            upside_pct=round(upside_pct, 1),
            rating=rating,
            confidence=0.6,
            assumptions={'peer_count': len(peers)},
            details={
                'peer_medians': {'pe': med_pe, 'pb': med_pb, 'ev_ebitda': med_ev_ebitda, 'ps': med_ps},
                'individual_valuations': {k: v for k, v in zip(['PE', 'PB', 'EV/EBITDA', 'PS'], valuations) if v}
            }
        )


# Convenience functions
def analyze_fundamentals(fundamentals: Dict, industry: str = 'default', peers: List[Dict] = None) -> Dict:
    """Complete fundamental analysis"""
    analyzer = FundamentalAnalyzer()
    
    ratios = analyzer.compute_ratios(fundamentals)
    score = analyzer.score_ratios(ratios, industry)
    dcf = analyzer.dcf_valuation(fundamentals)
    relative = analyzer.relative_valuation(fundamentals, peers or [])
    
    return {
        'ratios': ratios.to_dict(),
        'score': {
            'valuation': score.valuation_score,
            'quality': score.quality_score,
            'growth': score.growth_score,
            'financial_health': score.financial_health_score,
            'composite': score.composite_score,
            'rating': score.rating.value
        },
        'dcf': {
            'fair_value': dcf.fair_value,
            'upside_pct': dcf.upside_pct,
            'rating': dcf.rating.value,
            'details': dcf.details
        },
        'relative': {
            'fair_value': relative.fair_value,
            'upside_pct': relative.upside_pct,
            'rating': relative.rating.value,
            'details': relative.details
        }
    }