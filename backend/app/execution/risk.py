"""
Risk Management Engine
"""
import logging
from datetime import datetime, date, timedelta
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass
from enum import Enum
import math

from app.config import settings
from app.strategies import StrategySignal, SignalAction

logger = logging.getLogger(__name__)


class RiskLevel(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class RiskAction(Enum):
    ALLOW = "allow"
    REDUCE_SIZE = "reduce_size"
    REJECT = "reject"
    LIQUIDATE = "liquidate"


@dataclass
class RiskCheckResult:
    """Result of risk check"""
    action: RiskAction
    level: RiskLevel
    allowed: bool
    reason: str
    max_quantity: int = 0
    suggested_quantity: int = 0
    warnings: List[str] = None
    
    def __post_init__(self):
        if self.warnings is None:
            self.warnings = []


@dataclass
class PortfolioRisk:
    """Portfolio risk metrics"""
    total_exposure: float
    cash: float
    equity: float
    leverage: float
    var_95: float  # Value at Risk 95%
    var_99: float
    max_drawdown: float
    current_drawdown: float
    correlation_risk: float
    concentration_risk: float
    sector_exposure: Dict[str, float]
    risk_level: RiskLevel


class RiskManager:
    """Risk management engine"""
    
    def __init__(self):
        # Risk limits from settings
        self.max_trade_risk_pct = settings.default_max_trade_risk_pct / 100
        self.max_daily_loss_pct = settings.default_max_daily_loss_pct / 100
        self.max_portfolio_risk_pct = settings.default_max_portfolio_risk_pct / 100
        self.max_position_size_pct = settings.default_max_position_size_pct / 100
        self.max_sector_exposure_pct = 0.30  # 30% per sector
        self.max_single_stock_pct = 0.15  # 15% single stock
        self.max_correlation_exposure = 0.50  # 50% in correlated assets
        
        # Margin requirements
        self.initial_margin_pct = 0.25  # 25%
        self.maintenance_margin_pct = 0.15  # 15%
        
        # Tracking
        self.daily_pnl = 0.0
        self.daily_trades = 0
        self.max_daily_trades = 50
        self.day_start_equity = 0.0
        self.position_limits: Dict[str, int] = {}
        
    def check_pre_trade(
        self,
        signal: StrategySignal,
        quantity: int,
        portfolio: Dict,
        prices: Dict[str, float]
    ) -> RiskCheckResult:
        """Pre-trade risk check"""
        
        warnings = []
        price = signal.price
        position_value = quantity * price
        equity = portfolio.get('equity', 0)
        cash = portfolio.get('cash', 0)
        positions = portfolio.get('positions', {})
        
        # 1. Check daily loss limit
        if self.daily_pnl <= -equity * self.max_daily_loss_pct:
            return RiskCheckResult(
                action=RiskAction.REJECT,
                level=RiskLevel.CRITICAL,
                allowed=False,
                reason=f"Daily loss limit reached: {self.daily_pnl:.2f} <= -{equity * self.max_daily_loss_pct:.2f}",
                max_quantity=0,
                suggested_quantity=0
            )
        
        # 2. Check max trades per day
        if self.daily_trades >= self.max_daily_trades:
            return RiskCheckResult(
                action=RiskAction.REJECT,
                level=RiskLevel.HIGH,
                allowed=False,
                reason=f"Max daily trades reached: {self.daily_trades}",
                max_quantity=0,
                suggested_quantity=0
            )
        
        # 3. Check position size limit
        max_pos_value = equity * self.max_position_size_pct
        if position_value > max_pos_value:
            max_qty = int(max_pos_value / price)
            return RiskCheckResult(
                action=RiskAction.REDUCE_SIZE,
                level=RiskLevel.HIGH,
                allowed=False,
                reason=f"Position size exceeds limit: {position_value:.2f} > {max_pos_value:.2f}",
                max_quantity=max_qty,
                suggested_quantity=min(quantity, max_qty),
                warnings=[f"Reduce quantity to {max_qty}"]
            )
        
        # 4. Check cash availability (for buys)
        if signal.action == SignalAction.BUY:
            required_cash = position_value * (1 + self.initial_margin_pct)
            if required_cash > cash:
                max_qty = int(cash * 0.95 / price)  # 95% of cash
                return RiskCheckResult(
                    action=RiskAction.REDUCE_SIZE,
                    level=RiskLevel.HIGH,
                    allowed=False,
                    reason=f"Insufficient cash: need {required_cash:.2f}, have {cash:.2f}",
                    max_quantity=max_qty,
                    suggested_quantity=min(quantity, max_qty),
                    warnings=[f"Max affordable: {max_qty} shares"]
                )
        
        # 5. Check existing position concentration
        existing_pos = positions.get(signal.symbol, {})
        existing_qty = existing_pos.get('quantity', 0)
        existing_value = existing_qty * price
        new_total_value = existing_value + (position_value if signal.action == SignalAction.BUY else -position_value)
        
        if abs(new_total_value) > equity * self.max_single_stock_pct:
            # Allow reducing but not increasing
            if (signal.action == SignalAction.BUY and existing_qty > 0) or \
               (signal.action == SignalAction.SELL and existing_qty < 0):
                return RiskCheckResult(
                    action=RiskAction.REDUCE_SIZE,
                    level=RiskLevel.MEDIUM,
                    allowed=False,
                    reason=f"Single stock concentration limit: {abs(new_total_value)/equity*100:.1f}% > {self.max_single_stock_pct*100}%",
                    max_quantity=max(0, int(equity * self.max_single_stock_pct / price) - abs(existing_qty)),
                    suggested_quantity=0
                )
        
        # 6. Check trade risk (stop loss distance)
        if signal.stop_loss:
            risk_per_share = abs(price - signal.stop_loss)
            trade_risk = risk_per_share * quantity
            max_trade_risk = equity * self.max_trade_risk_pct
            
            if trade_risk > max_trade_risk:
                max_qty = int(max_trade_risk / risk_per_share) if risk_per_share > 0 else 0
                return RiskCheckResult(
                    action=RiskAction.REDUCE_SIZE,
                    level=RiskLevel.MEDIUM,
                    allowed=False,
                    reason=f"Trade risk exceeds limit: {trade_risk:.2f} > {max_trade_risk:.2f}",
                    max_quantity=max_qty,
                    suggested_quantity=min(quantity, max_qty),
                    warnings=[f"Max qty for risk limit: {max_qty}"]
                )
        
        # 7. Check portfolio risk (VaR approximation)
        portfolio_var = self._estimate_portfolio_var(portfolio, prices, signal, quantity)
        if portfolio_var > equity * self.max_portfolio_risk_pct:
            return RiskCheckResult(
                action=RiskAction.REDUCE_SIZE,
                level=RiskLevel.HIGH,
                reason=f"Portfolio VaR would exceed limit: {portfolio_var:.2f} > {equity * self.max_portfolio_risk_pct:.2f}",
                allowed=False,
                max_quantity=0,
                suggested_quantity=0
            )
        
        # 8. Check sector concentration
        sector = self._get_sector(signal.symbol)
        if sector:
            sector_exposure = self._calculate_sector_exposure(portfolio, prices, sector)
            new_sector_exposure = sector_exposure + (position_value if signal.action == SignalAction.BUY else -position_value)
            if new_sector_exposure > equity * self.max_sector_exposure_pct:
                return RiskCheckResult(
                    action=RiskAction.REDUCE_SIZE,
                    level=RiskLevel.MEDIUM,
                    allowed=False,
                    reason=f"Sector {sector} concentration limit: {new_sector_exposure/equity*100:.1f}% > {self.max_sector_exposure_pct*100}%",
                    max_quantity=0,
                    suggested_quantity=0
                )
        
        # All checks passed
        return RiskCheckResult(
            action=RiskAction.ALLOW,
            level=RiskLevel.LOW,
            allowed=True,
            reason="All risk checks passed",
            max_quantity=quantity,
            suggested_quantity=quantity,
            warnings=warnings
        )
    
    def check_portfolio_risk(
        self,
        portfolio: Dict,
        prices: Dict[str, float]
    ) -> PortfolioRisk:
        """Check overall portfolio risk"""
        
        equity = portfolio.get('equity', 0)
        cash = portfolio.get('cash', 0)
        positions = portfolio.get('positions', {})
        
        # Calculate exposures
        total_exposure = sum(
            abs(pos.get('quantity', 0) * prices.get(sym, pos.get('avg_price', 0)))
            for sym, pos in positions.items()
        )
        
        leverage = total_exposure / equity if equity > 0 else 0
        
        # VaR estimation (simplified)
        var_95 = self._calculate_var(positions, prices, 0.95)
        var_99 = self._calculate_var(positions, prices, 0.99)
        
        # Drawdown
        peak_equity = portfolio.get('peak_equity', equity)
        max_dd = portfolio.get('max_drawdown', 0)
        current_dd = (peak_equity - equity) / peak_equity * 100 if peak_equity > 0 else 0
        
        # Concentration risk
        position_values = [
            abs(pos.get('quantity', 0) * prices.get(sym, pos.get('avg_price', 0)))
            for sym, pos in positions.items()
        ]
        concentration = max(position_values) / equity * 100 if equity > 0 and position_values else 0
        
        # Correlation risk (simplified)
        correlation_risk = self._estimate_correlation_risk(positions)
        
        # Sector exposure
        sector_exposure = {}
        for sym, pos in positions.items():
            sector = self._get_sector(sym)
            if sector:
                val = pos.get('quantity', 0) * prices.get(sym, pos.get('avg_price', 0))
                sector_exposure[sector] = sector_exposure.get(sector, 0) + val
        
        # Determine overall risk level
        risk_factors = [
            leverage > 2.0,
            current_dd > 10,
            concentration > 20,
            correlation_risk > 0.7,
            abs(self.daily_pnl) > equity * self.max_daily_loss_pct * 0.8
        ]
        
        risk_level = RiskLevel.LOW
        if sum(risk_factors) >= 3:
            risk_level = RiskLevel.CRITICAL
        elif sum(risk_factors) >= 2:
            risk_level = RiskLevel.HIGH
        elif sum(risk_factors) >= 1:
            risk_level = RiskLevel.MEDIUM
        
        return PortfolioRisk(
            total_exposure=total_exposure,
            cash=cash,
            equity=equity,
            leverage=leverage,
            var_95=var_95,
            var_99=var_99,
            max_drawdown=max_dd,
            current_drawdown=current_dd,
            correlation_risk=correlation_risk,
            concentration_risk=concentration,
            sector_exposure=sector_exposure,
            risk_level=risk_level
        )
    
    def _estimate_portfolio_var(
        self, 
        portfolio: Dict, 
        prices: Dict[str, float],
        signal: StrategySignal,
        quantity: int
    ) -> float:
        """Estimate portfolio VaR after trade"""
        # Simplified: assume 2% daily volatility per position
        positions = portfolio.get('positions', {})
        equity = portfolio.get('equity', 0)
        
        # Current portfolio variance (simplified)
        current_var = 0
        for sym, pos in positions.items():
            pos_value = abs(pos.get('quantity', 0) * prices.get(sym, 0))
            current_var += (pos_value * 0.02) ** 2  # 2% daily vol
        
        # Add new position
        new_pos_value = quantity * signal.price
        new_var = current_var + (new_pos_value * 0.02) ** 2
        
        # 95% VaR = 1.65 * sqrt(variance)
        return 1.65 * math.sqrt(new_var)
    
    def _calculate_var(self, positions: Dict, prices: Dict, confidence: float) -> float:
        """Calculate portfolio VaR"""
        if not positions:
            return 0.0
        
        z_score = 1.65 if confidence == 0.95 else 2.33
        
        # Simplified: assume 2% daily vol, 0.3 correlation
        total_value = sum(
            abs(pos.get('quantity', 0) * prices.get(sym, pos.get('avg_price', 0)))
            for sym, pos in positions.items()
        )
        
        # Portfolio variance with correlation
        n = len(positions)
        avg_corr = 0.3
        portfolio_var = total_value * 0.02 * math.sqrt(1 + (n - 1) * avg_corr)
        
        return z_score * portfolio_var
    
    def _estimate_correlation_risk(self, positions: Dict) -> float:
        """Estimate correlation risk (0-1)"""
        # Simplified: based on number of positions and sectors
        n = len([p for p in positions.values() if p.get('quantity', 0) != 0])
        if n <= 1:
            return 0.0
        elif n <= 3:
            return 0.3
        elif n <= 5:
            return 0.5
        else:
            return 0.7
    
    def _get_sector(self, symbol: str) -> Optional[str]:
        """Get sector for symbol"""
        sector_map = {
            'RELIANCE': 'Energy', 'ONGC': 'Energy', 'IOC': 'Energy', 'BPCL': 'Energy',
            'TCS': 'IT', 'INFY': 'IT', 'WIPRO': 'IT', 'HCLTECH': 'IT', 'TECHM': 'IT',
            'HDFCBANK': 'Banking', 'ICICIBANK': 'Banking', 'SBIN': 'Banking', 
            'KOTAKBANK': 'Banking', 'AXISBANK': 'Banking',
            'SUNPHARMA': 'Pharma', 'DRREDDY': 'Pharma', 'CIPLA': 'Pharma',
            'MARUTI': 'Auto', 'TATAMOTORS': 'Auto', 'M&M': 'Auto',
            'HINDUNILVR': 'FMCG', 'ITC': 'FMCG', 'NESTLEIND': 'FMCG',
            'TATASTEEL': 'Metals', 'JSWSTEEL': 'Metals', 'HINDALCO': 'Metals',
        }
        return sector_map.get(symbol.upper())
    
    def _calculate_sector_exposure(
        self, 
        portfolio: Dict, 
        prices: Dict[str, float], 
        sector: str
    ) -> float:
        """Calculate current sector exposure"""
        positions = portfolio.get('positions', {})
        exposure = 0.0
        
        for sym, pos in positions.items():
            if self._get_sector(sym) == sector:
                qty = pos.get('quantity', 0)
                price = prices.get(sym, pos.get('avg_price', 0))
                exposure += qty * price
        
        return exposure
    
    def update_daily_pnl(self, pnl: float) -> None:
        """Update daily P&L"""
        self.daily_pnl = pnl
    
    def increment_trade_count(self) -> None:
        """Increment daily trade counter"""
        self.daily_trades += 1
    
    def reset_daily(self, equity: float) -> None:
        """Reset daily counters"""
        self.daily_pnl = 0.0
        self.daily_trades = 0
        self.day_start_equity = equity
    
    def should_liquidate(self, portfolio: Dict, prices: Dict) -> Tuple[bool, str]:
        """Check if portfolio should be liquidated"""
        equity = portfolio.get('equity', 0)
        peak = portfolio.get('peak_equity', equity)
        
        # Margin call
        if equity < portfolio.get('used_margin', 0) * 1.2:
            return True, "Margin call: equity below maintenance margin"
        
        # Max drawdown
        if peak > 0 and (peak - equity) / peak > 0.20:  # 20% max drawdown
            return True, f"Max drawdown exceeded: {(peak - equity)/peak*100:.1f}%"
        
        # Daily loss limit
        if self.daily_pnl < -equity * self.max_daily_loss_pct:
            return True, f"Daily loss limit: {self.daily_pnl:.2f}"
        
        return False, ""


# Global risk manager instance
risk_manager = RiskManager()