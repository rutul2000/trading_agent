"""
Options Analysis - Greeks, OI Analysis, IV Surface, Max Pain
"""
import math
import logging
from datetime import datetime, date, timedelta
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass
from enum import Enum
import numpy as np
from scipy.stats import norm
from scipy.optimize import brentq

logger = logging.getLogger(__name__)


class OptionType(Enum):
    CALL = "CE"
    PUT = "PE"


@dataclass
class Greeks:
    """Option Greeks"""
    delta: float
    gamma: float
    theta: float
    vega: float
    rho: float
    implied_volatility: float


@dataclass
class OptionChainSnapshot:
    """Single option chain data point"""
    symbol: str
    expiry: date
    strike: float
    option_type: OptionType
    oi: int
    oi_change: int
    volume: int
    iv: float
    ltp: float
    bid: float
    ask: float
    greeks: Optional[Greeks] = None


@dataclass
class OIAnalysis:
    """Open Interest Analysis"""
    symbol: str
    expiry: date
    total_ce_oi: int
    total_pe_oi: int
    pcr_oi: float
    pcr_volume: float
    max_pain: float
    support_strikes: List[float]  # High PE OI
    resistance_strikes: List[float]  # High CE OI
    oi_change_analysis: Dict  # Long buildup, short covering, etc.
    timestamp: datetime


@dataclass
class IVSurface:
    """Implied Volatility Surface"""
    symbol: str
    expiry: date
    atm_iv: float
    iv_skew: Dict[float, float]  # strike -> iv
    iv_term_structure: Dict[date, float]  # expiry -> atm_iv
    iv_rank: float  # 0-100 percentile
    iv_percentile: float
    timestamp: datetime


@dataclass
class OptionStrategy:
    """Option strategy analysis"""
    name: str
    legs: List[Dict]  # [{strike, type, qty, action}]
    net_premium: float
    max_profit: float
    max_loss: float
    breakeven_points: List[float]
    greeks: Greeks
    probability_of_profit: float
    risk_reward: float


class BlackScholes:
    """Black-Scholes option pricing and Greeks"""
    
    @staticmethod
    def calculate(
        S: float,      # Spot price
        K: float,      # Strike price
        T: float,      # Time to expiry (years)
        r: float,      # Risk-free rate
        sigma: float,  # Volatility
        option_type: OptionType = OptionType.CALL
    ) -> Dict[str, float]:
        """Calculate option price and Greeks"""
        if T <= 0 or sigma <= 0:
            # At expiry
            if option_type == OptionType.CALL:
                price = max(S - K, 0)
            else:
                price = max(K - S, 0)
            return {'price': price, 'delta': 0, 'gamma': 0, 'theta': 0, 'vega': 0, 'rho': 0}
        
        d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
        d2 = d1 - sigma * math.sqrt(T)
        
        if option_type == OptionType.CALL:
            price = S * norm.cdf(d1) - K * math.exp(-r * T) * norm.cdf(d2)
            delta = norm.cdf(d1)
            theta = (-S * norm.pdf(d1) * sigma / (2 * math.sqrt(T)) 
                     - r * K * math.exp(-r * T) * norm.cdf(d2)) / 365
            rho = K * T * math.exp(-r * T) * norm.cdf(d2) / 100
        else:
            price = K * math.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1)
            delta = norm.cdf(d1) - 1
            theta = (-S * norm.pdf(d1) * sigma / (2 * math.sqrt(T)) 
                     + r * K * math.exp(-r * T) * norm.cdf(-d2)) / 365
            rho = -K * T * math.exp(-r * T) * norm.cdf(-d2) / 100
        
        gamma = norm.pdf(d1) / (S * sigma * math.sqrt(T))
        vega = S * math.sqrt(T) * norm.pdf(d1) / 100
        
        return {
            'price': price,
            'delta': delta,
            'gamma': gamma,
            'theta': theta,
            'vega': vega,
            'rho': rho
        }
    
    @staticmethod
    def implied_volatility(
        price: float,
        S: float,
        K: float,
        T: float,
        r: float,
        option_type: OptionType = OptionType.CALL
    ) -> float:
        """Calculate implied volatility using Brent's method"""
        if price <= 0 or S <= 0 or K <= 0 or T <= 0:
            return 0.0
        
        def objective(sigma):
            return BlackScholes.calculate(S, K, T, r, sigma, option_type)['price'] - price
        
        try:
            # Check bounds
            intrinsic = max(S - K, 0) if option_type == OptionType.CALL else max(K - S, 0)
            if price < intrinsic * 0.99:  # Price below intrinsic (arbitrage)
                return 0.0
            
            iv = brentq(objective, 0.001, 5.0, xtol=1e-6, maxiter=100)
            return max(iv, 0.001)
        except ValueError:
            return 0.0


class OptionsAnalyzer:
    """Main options analysis engine"""
    
    def __init__(self, risk_free_rate: float = 0.07):  # 7% default
        self.risk_free_rate = risk_free_rate
    
    def compute_greeks(
        self,
        spot: float,
        strike: float,
        expiry: date,
        iv: float,
        option_type: OptionType
    ) -> Greeks:
        """Compute Greeks for an option"""
        T = self._time_to_expiry(expiry)
        result = BlackScholes.calculate(spot, strike, T, self.risk_free_rate, iv, option_type)
        
        return Greeks(
            delta=result['delta'],
            gamma=result['gamma'],
            theta=result['theta'],
            vega=result['vega'],
            rho=result['rho'],
            implied_volatility=iv
        )
    
    def analyze_oi(self, chain: List[OptionChainSnapshot], spot: float) -> OIAnalysis:
        """Analyze open interest across strikes"""
        if not chain:
            return OIAnalysis(
                symbol="", expiry=date.today(), total_ce_oi=0, total_pe_oi=0,
                pcr_oi=0, pcr_volume=0, max_pain=spot,
                support_strikes=[], resistance_strikes=[],
                oi_change_analysis={}, timestamp=datetime.now()
            )
        
        symbol = chain[0].symbol
        expiry = chain[0].expiry
        
        # Separate CE and PE
        ce_data = [c for c in chain if c.option_type == OptionType.CALL]
        pe_data = [c for c in chain if c.option_type == OptionType.PUT]
        
        # Total OI
        total_ce_oi = sum(c.oi for c in ce_data)
        total_pe_oi = sum(c.oi for c in pe_data)
        
        # PCR
        pcr_oi = total_pe_oi / total_ce_oi if total_ce_oi > 0 else 0
        total_ce_vol = sum(c.volume for c in ce_data)
        total_pe_vol = sum(c.volume for c in pe_data)
        pcr_volume = total_pe_vol / total_ce_vol if total_ce_vol > 0 else 0
        
        # Max Pain Calculation
        max_pain = self._calculate_max_pain(chain, spot)
        
        # Support/Resistance from OI
        support_strikes = self._get_high_oi_strikes(pe_data, top_n=3)  # High PE OI = support
        resistance_strikes = self._get_high_oi_strikes(ce_data, top_n=3)  # High CE OI = resistance
        
        # OI Change Analysis
        oi_change_analysis = self._analyze_oi_changes(chain)
        
        return OIAnalysis(
            symbol=symbol,
            expiry=expiry,
            total_ce_oi=total_ce_oi,
            total_pe_oi=total_pe_oi,
            pcr_oi=pcr_oi,
            pcr_volume=pcr_volume,
            max_pain=max_pain,
            support_strikes=support_strikes,
            resistance_strikes=resistance_strikes,
            oi_change_analysis=oi_change_analysis,
            timestamp=datetime.now()
        )
    
    def _calculate_max_pain(self, chain: List[OptionChainSnapshot], spot: float) -> float:
        """Calculate max pain strike"""
        strikes = sorted(set(c.strike for c in chain))
        min_pain = float('inf')
        max_pain_strike = spot
        
        for strike in strikes:
            total_pain = 0
            for contract in chain:
                intrinsic = 0
                if contract.option_type == OptionType.CALL and strike > contract.strike:
                    intrinsic = (strike - contract.strike) * contract.oi
                elif contract.option_type == OptionType.PUT and strike < contract.strike:
                    intrinsic = (contract.strike - strike) * contract.oi
                total_pain += intrinsic
            
            if total_pain < min_pain:
                min_pain = total_pain
                max_pain_strike = strike
        
        return max_pain_strike
    
    def _get_high_oi_strikes(self, data: List[OptionChainSnapshot], top_n: int = 3) -> List[float]:
        """Get strikes with highest OI"""
        sorted_data = sorted(data, key=lambda x: x.oi, reverse=True)
        return [c.strike for c in sorted_data[:top_n]]
    
    def _analyze_oi_changes(self, chain: List[OptionChainSnapshot]) -> Dict:
        """Analyze OI changes for long buildup/short covering"""
        analysis = {
            'long_buildup': [],      # OI up, Price up
            'short_covering': [],    # OI down, Price up
            'short_buildup': [],     # OI up, Price down
            'long_unwinding': []     # OI down, Price down
        }
        
        for contract in chain:
            if contract.oi_change == 0 or contract.ltp == 0:
                continue
            
            # We need previous price to determine price direction
            # Simplified: use LTP vs (strike +/- premium) as proxy
            # In practice, compare with previous close
            
            # For now, categorize by OI change only
            if contract.oi_change > 0:
                if contract.option_type == OptionType.CALL:
                    analysis['short_buildup'].append(contract.strike)
                else:
                    analysis['long_buildup'].append(contract.strike)
            else:
                if contract.option_type == OptionType.CALL:
                    analysis['long_unwinding'].append(contract.strike)
                else:
                    analysis['short_covering'].append(contract.strike)
        
        return analysis
    
    def build_iv_surface(
        self, 
        chain: List[OptionChainSnapshot], 
        spot: float,
        all_expiries_chains: Dict[date, List[OptionChainSnapshot]] = None
    ) -> IVSurface:
        """Build IV surface from option chain"""
        if not chain:
            return IVSurface(
                symbol="", expiry=date.today(), atm_iv=0,
                iv_skew={}, iv_term_structure={},
                iv_rank=0, iv_percentile=0, timestamp=datetime.now()
            )
        
        symbol = chain[0].symbol
        expiry = chain[0].expiry
        
        # ATM IV
        atm_strike = min(chain, key=lambda x: abs(x.strike - spot)).strike
        atm_contracts = [c for c in chain if c.strike == atm_strike]
        atm_iv = np.mean([c.iv for c in atm_contracts if c.iv > 0]) if atm_contracts else 0
        
        # IV Skew (smile/smirk)
        iv_skew = {}
        for contract in chain:
            if contract.iv > 0:
                iv_skew[contract.strike] = contract.iv
        
        # IV Term Structure (if multiple expiries provided)
        iv_term_structure = {}
        if all_expiries_chains:
            for exp, exp_chain in all_expiries_chains.items():
                exp_atm = min(exp_chain, key=lambda x: abs(x.strike - spot)).strike
                exp_atm_contracts = [c for c in exp_chain if c.strike == exp_atm]
                exp_atm_iv = np.mean([c.iv for c in exp_atm_contracts if c.iv > 0]) if exp_atm_contracts else 0
                iv_term_structure[exp] = exp_atm_iv
        
        # IV Rank/Percentile (would need historical data)
        # Placeholder - in production, compute from historical IV data
        iv_rank = 50.0
        iv_percentile = 50.0
        
        return IVSurface(
            symbol=symbol,
            expiry=expiry,
            atm_iv=atm_iv,
            iv_skew=iv_skew,
            iv_term_structure=iv_term_structure,
            iv_rank=iv_rank,
            iv_percentile=iv_percentile,
            timestamp=datetime.now()
        )
    
    def analyze_strategies(
        self, 
        chain: List[OptionChainSnapshot], 
        spot: float,
        expiry: date
    ) -> List[OptionStrategy]:
        """Analyze common option strategies"""
        strategies = []
        
        # Get ATM strike
        atm_strike = min(chain, key=lambda x: abs(x.strike - spot)).strike
        
        # Straddle (ATM Call + ATM Put)
        straddle = self._analyze_straddle(chain, atm_strike, spot, expiry)
        if straddle:
            strategies.append(straddle)
        
        # Strangle (OTM Call + OTM Put)
        strangle = self._analyze_strangle(chain, atm_strike, spot, expiry)
        if strangle:
            strategies.append(strangle)
        
        # Iron Condor
        iron_condor = self._analyze_iron_condor(chain, atm_strike, spot, expiry)
        if iron_condor:
            strategies.append(iron_condor)
        
        # Bull Call Spread
        bull_call = self._analyze_bull_call_spread(chain, atm_strike, spot, expiry)
        if bull_call:
            strategies.append(bull_call)
        
        # Bear Put Spread
        bear_put = self._analyze_bear_put_spread(chain, atm_strike, spot, expiry)
        if bear_put:
            strategies.append(bear_put)
        
        return strategies
    
    def _analyze_straddle(
        self, chain: List[OptionChainSnapshot], atm_strike: float, 
        spot: float, expiry: date
    ) -> Optional[OptionStrategy]:
        """Long Straddle: Buy ATM Call + Buy ATM Put"""
        call = next((c for c in chain if c.strike == atm_strike and c.option_type == OptionType.CALL), None)
        put = next((c for c in chain if c.strike == atm_strike and c.option_type == OptionType.PUT), None)
        
        if not call or not put:
            return None
        
        net_premium = call.ltp + put.ltp
        upper_be = atm_strike + net_premium
        lower_be = atm_strike - net_premium
        
        # Combined Greeks (approximate)
        T = self._time_to_expiry(expiry)
        call_greeks = BlackScholes.calculate(spot, atm_strike, T, self.risk_free_rate, call.iv, OptionType.CALL)
        put_greeks = BlackScholes.calculate(spot, atm_strike, T, self.risk_free_rate, put.iv, OptionType.PUT)
        
        combined_greeks = Greeks(
            delta=call_greeks['delta'] + put_greeks['delta'],
            gamma=call_greeks['gamma'] + put_greeks['gamma'],
            theta=call_greeks['theta'] + put_greeks['theta'],
            vega=call_greeks['vega'] + put_greeks['vega'],
            rho=call_greeks['rho'] + put_greeks['rho'],
            implied_volatility=(call.iv + put.iv) / 2
        )
        
        return OptionStrategy(
            name="Long Straddle",
            legs=[
                {'strike': atm_strike, 'type': 'CE', 'qty': 1, 'action': 'BUY', 'premium': call.ltp},
                {'strike': atm_strike, 'type': 'PE', 'qty': 1, 'action': 'BUY', 'premium': put.ltp}
            ],
            net_premium=net_premium,
            max_profit=float('inf'),
            max_loss=net_premium,
            breakeven_points=[lower_be, upper_be],
            greeks=combined_greeks,
            probability_of_profit=self._prob_profit_straddle(spot, atm_strike, net_premium, T),
            risk_reward=float('inf')
        )
    
    def _analyze_strangle(
        self, chain: List[OptionChainSnapshot], atm_strike: float,
        spot: float, expiry: date
    ) -> Optional[OptionStrategy]:
        """Long Strangle: Buy OTM Call + Buy OTM Put"""
        # Find OTM strikes (typically 1-2 strikes away)
        call_strikes = sorted(set(c.strike for c in chain if c.option_type == OptionType.CALL and c.strike > spot))
        put_strikes = sorted(set(c.strike for c in chain if c.option_type == OptionType.PUT and c.strike < spot), reverse=True)
        
        if not call_strikes or not put_strikes:
            return None
        
        call_strike = call_strikes[0]  # First OTM call
        put_strike = put_strikes[0]    # First OTM put
        
        call = next((c for c in chain if c.strike == call_strike and c.option_type == OptionType.CALL), None)
        put = next((c for c in chain if c.strike == put_strike and c.option_type == OptionType.PUT), None)
        
        if not call or not put:
            return None
        
        net_premium = call.ltp + put.ltp
        upper_be = call_strike + net_premium
        lower_be = put_strike - net_premium
        
        T = self._time_to_expiry(expiry)
        call_greeks = BlackScholes.calculate(spot, call_strike, T, self.risk_free_rate, call.iv, OptionType.CALL)
        put_greeks = BlackScholes.calculate(spot, put_strike, T, self.risk_free_rate, put.iv, OptionType.PUT)
        
        combined_greeks = Greeks(
            delta=call_greeks['delta'] + put_greeks['delta'],
            gamma=call_greeks['gamma'] + put_greeks['gamma'],
            theta=call_greeks['theta'] + put_greeks['theta'],
            vega=call_greeks['vega'] + put_greeks['vega'],
            rho=call_greeks['rho'] + put_greeks['rho'],
            implied_volatility=(call.iv + put.iv) / 2
        )
        
        return OptionStrategy(
            name="Long Strangle",
            legs=[
                {'strike': call_strike, 'type': 'CE', 'qty': 1, 'action': 'BUY', 'premium': call.ltp},
                {'strike': put_strike, 'type': 'PE', 'qty': 1, 'action': 'BUY', 'premium': put.ltp}
            ],
            net_premium=net_premium,
            max_profit=float('inf'),
            max_loss=net_premium,
            breakeven_points=[lower_be, upper_be],
            greeks=combined_greeks,
            probability_of_profit=self._prob_profit_strangle(spot, put_strike, call_strike, net_premium, T),
            risk_reward=float('inf')
        )
    
    def _analyze_iron_condor(
        self, chain: List[OptionChainSnapshot], atm_strike: float,
        spot: float, expiry: date
    ) -> Optional[OptionStrategy]:
        """Iron Condor: Sell OTM Call Spread + Sell OTM Put Spread"""
        # Simplified: Sell 1 strike OTM call, Buy 2 strike OTM call
        # Sell 1 strike OTM put, Buy 2 strike OTM put
        
        call_strikes = sorted(set(c.strike for c in chain if c.option_type == OptionType.CALL and c.strike > spot))
        put_strikes = sorted(set(c.strike for c in chain if c.option_type == OptionType.PUT and c.strike < spot), reverse=True)
        
        if len(call_strikes) < 2 or len(put_strikes) < 2:
            return None
        
        # Short strikes (1 OTM)
        short_call_strike = call_strikes[0]
        short_put_strike = put_strikes[0]
        # Long strikes (2 OTM)
        long_call_strike = call_strikes[1]
        long_put_strike = put_strikes[1]
        
        short_call = next((c for c in chain if c.strike == short_call_strike and c.option_type == OptionType.CALL), None)
        long_call = next((c for c in chain if c.strike == long_call_strike and c.option_type == OptionType.CALL), None)
        short_put = next((c for c in chain if c.strike == short_put_strike and c.option_type == OptionType.PUT), None)
        long_put = next((c for c in chain if c.strike == long_put_strike and c.option_type == OptionType.PUT), None)
        
        if not all([short_call, long_call, short_put, long_put]):
            return None
        
        net_credit = (short_call.ltp + short_put.ltp) - (long_call.ltp + long_put.ltp)
        max_loss = (long_call_strike - short_call_strike) - net_credit  # Width - credit
        
        upper_be = short_call_strike + net_credit
        lower_be = short_put_strike - net_credit
        
        return OptionStrategy(
            name="Iron Condor",
            legs=[
                {'strike': short_call_strike, 'type': 'CE', 'qty': 1, 'action': 'SELL', 'premium': short_call.ltp},
                {'strike': long_call_strike, 'type': 'CE', 'qty': 1, 'action': 'BUY', 'premium': long_call.ltp},
                {'strike': short_put_strike, 'type': 'PE', 'qty': 1, 'action': 'SELL', 'premium': short_put.ltp},
                {'strike': long_put_strike, 'type': 'PE', 'qty': 1, 'action': 'BUY', 'premium': long_put.ltp}
            ],
            net_premium=-net_credit,  # Negative = credit received
            max_profit=net_credit,
            max_loss=max_loss,
            breakeven_points=[lower_be, upper_be],
            greeks=Greeks(0, 0, 0, 0, 0, 0),  # Simplified
            probability_of_profit=0.65,  # Typical for IC
            risk_reward=net_credit / max_loss if max_loss > 0 else 0
        )
    
    def _analyze_bull_call_spread(
        self, chain: List[OptionChainSnapshot], atm_strike: float,
        spot: float, expiry: date
    ) -> Optional[OptionStrategy]:
        """Bull Call Spread: Buy ATM Call, Sell OTM Call"""
        call_strikes = sorted(set(c.strike for c in chain if c.option_type == OptionType.CALL))
        
        # Buy ATM or slightly OTM, sell further OTM
        buy_strike = min(call_strikes, key=lambda x: abs(x - spot))
        sell_strikes = [s for s in call_strikes if s > buy_strike]
        
        if not sell_strikes:
            return None
        
        sell_strike = sell_strikes[0]
        
        buy_call = next((c for c in chain if c.strike == buy_strike and c.option_type == OptionType.CALL), None)
        sell_call = next((c for c in chain if c.strike == sell_strike and c.option_type == OptionType.CALL), None)
        
        if not buy_call or not sell_call:
            return None
        
        net_debit = buy_call.ltp - sell_call.ltp
        max_profit = (sell_strike - buy_strike) - net_debit
        max_loss = net_debit
        breakeven = buy_strike + net_debit
        
        return OptionStrategy(
            name="Bull Call Spread",
            legs=[
                {'strike': buy_strike, 'type': 'CE', 'qty': 1, 'action': 'BUY', 'premium': buy_call.ltp},
                {'strike': sell_strike, 'type': 'CE', 'qty': 1, 'action': 'SELL', 'premium': sell_call.ltp}
            ],
            net_premium=net_debit,
            max_profit=max_profit,
            max_loss=max_loss,
            breakeven_points=[breakeven],
            greeks=Greeks(0, 0, 0, 0, 0, 0),
            probability_of_profit=0.55,
            risk_reward=max_profit / max_loss if max_loss > 0 else 0
        )
    
    def _analyze_bear_put_spread(
        self, chain: List[OptionChainSnapshot], atm_strike: float,
        spot: float, expiry: date
    ) -> Optional[OptionStrategy]:
        """Bear Put Spread: Buy ATM Put, Sell OTM Put"""
        put_strikes = sorted(set(c.strike for c in chain if c.option_type == OptionType.PUT), reverse=True)
        
        buy_strike = min(put_strikes, key=lambda x: abs(x - spot))
        sell_strikes = [s for s in put_strikes if s < buy_strike]
        
        if not sell_strikes:
            return None
        
        sell_strike = sell_strikes[0]
        
        buy_put = next((c for c in chain if c.strike == buy_strike and c.option_type == OptionType.PUT), None)
        sell_put = next((c for c in chain if c.strike == sell_strike and c.option_type == OptionType.PUT), None)
        
        if not buy_put or not sell_put:
            return None
        
        net_debit = buy_put.ltp - sell_put.ltp
        max_profit = (buy_strike - sell_strike) - net_debit
        max_loss = net_debit
        breakeven = buy_strike - net_debit
        
        return OptionStrategy(
            name="Bear Put Spread",
            legs=[
                {'strike': buy_strike, 'type': 'PE', 'qty': 1, 'action': 'BUY', 'premium': buy_put.ltp},
                {'strike': sell_strike, 'type': 'PE', 'qty': 1, 'action': 'SELL', 'premium': sell_put.ltp}
            ],
            net_premium=net_debit,
            max_profit=max_profit,
            max_loss=max_loss,
            breakeven_points=[breakeven],
            greeks=Greeks(0, 0, 0, 0, 0, 0),
            probability_of_profit=0.55,
            risk_reward=max_profit / max_loss if max_loss > 0 else 0
        )
    
    def _prob_profit_straddle(self, spot: float, strike: float, premium: float, T: float) -> float:
        """Approximate probability of profit for straddle"""
        # Profit if spot moves beyond breakevens
        # Simplified: assume normal distribution
        std_move = spot * 0.2 * math.sqrt(T)  # Rough 20% annualized vol
        upper_prob = 1 - norm.cdf((strike + premium - spot) / std_move)
        lower_prob = norm.cdf((strike - premium - spot) / std_move)
        return upper_prob + lower_prob
    
    def _prob_profit_strangle(self, spot: float, put_strike: float, call_strike: float, 
                              premium: float, T: float) -> float:
        """Approximate probability of profit for strangle"""
        std_move = spot * 0.2 * math.sqrt(T)
        upper_prob = 1 - norm.cdf((call_strike + premium - spot) / std_move)
        lower_prob = norm.cdf((put_strike - premium - spot) / std_move)
        return upper_prob + lower_prob
    
    def _time_to_expiry(self, expiry: date) -> float:
        """Calculate time to expiry in years"""
        now = datetime.now()
        expiry_dt = datetime.combine(expiry, datetime.min.time())
        # Assume market closes at 15:30
        expiry_dt = expiry_dt.replace(hour=15, minute=30)
        diff = expiry_dt - now
        return max(diff.total_seconds() / (365 * 24 * 3600), 0)


# Convenience functions
def compute_greeks(spot: float, strike: float, expiry: date, iv: float, 
                   option_type: str, r: float = 0.07) -> Dict:
    """Compute Greeks for an option"""
    analyzer = OptionsAnalyzer(r)
    opt_type = OptionType.CALL if option_type == 'CE' else OptionType.PUT
    greeks = analyzer.compute_greeks(spot, strike, expiry, iv, opt_type)
    return {
        'delta': greeks.delta,
        'gamma': greeks.gamma,
        'theta': greeks.theta,
        'vega': greeks.vega,
        'rho': greeks.rho,
        'iv': greeks.implied_volatility
    }


def analyze_option_chain(chain: List[Dict], spot: float) -> Dict:
    """Analyze full option chain"""
    analyzer = OptionsAnalyzer()
    
    # Convert to snapshots
    snapshots = []
    for c in chain:
        snapshots.append(OptionChainSnapshot(
            symbol=c.get('symbol', ''),
            expiry=c.get('expiry', date.today()),
            strike=c.get('strike', 0),
            option_type=OptionType(c.get('option_type', 'CE')),
            oi=c.get('oi', 0),
            oi_change=c.get('oi_change', 0),
            volume=c.get('volume', 0),
            iv=c.get('iv', 0),
            ltp=c.get('ltp', 0),
            bid=c.get('bid', 0),
            ask=c.get('ask', 0)
        ))
    
    oi_analysis = analyzer.analyze_oi(snapshots, spot)
    iv_surface = analyzer.build_iv_surface(snapshots, spot)
    strategies = analyzer.analyze_strategies(snapshots, spot, snapshots[0].expiry)
    
    return {
        'oi_analysis': {
            'total_ce_oi': oi_analysis.total_ce_oi,
            'total_pe_oi': oi_analysis.total_pe_oi,
            'pcr_oi': oi_analysis.pcr_oi,
            'pcr_volume': oi_analysis.pcr_volume,
            'max_pain': oi_analysis.max_pain,
            'support_strikes': oi_analysis.support_strikes,
            'resistance_strikes': oi_analysis.resistance_strikes,
            'oi_change_analysis': oi_analysis.oi_change_analysis
        },
        'iv_surface': {
            'atm_iv': iv_surface.atm_iv,
            'iv_skew': iv_surface.iv_skew,
            'iv_term_structure': {k.isoformat(): v for k, v in iv_surface.iv_term_structure.items()},
            'iv_rank': iv_surface.iv_rank,
            'iv_percentile': iv_surface.iv_percentile
        },
        'strategies': [
            {
                'name': s.name,
                'legs': s.legs,
                'net_premium': s.net_premium,
                'max_profit': s.max_profit,
                'max_loss': s.max_loss,
                'breakeven_points': s.breakeven_points,
                'probability_of_profit': s.probability_of_profit,
                'risk_reward': s.risk_reward
            }
            for s in strategies
        ]
    }