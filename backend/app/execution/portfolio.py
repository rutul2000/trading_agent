"""
Portfolio Tracking & Analytics
"""
import logging
from datetime import datetime, date, timedelta
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from collections import defaultdict
import math
import statistics

logger = logging.getLogger(__name__)


@dataclass
class Trade:
    """Individual trade record"""
    trade_id: str
    symbol: str
    side: str  # BUY/SELL
    quantity: int
    entry_price: float
    exit_price: float
    entry_time: datetime
    exit_time: datetime
    pnl: float
    pnl_pct: float
    commission: float
    hold_time: timedelta
    signal_id: Optional[int] = None
    strategy_name: str = ""
    
    def to_dict(self) -> Dict:
        return {
            'trade_id': self.trade_id,
            'symbol': self.symbol,
            'side': self.side,
            'quantity': self.quantity,
            'entry_price': self.entry_price,
            'exit_price': self.exit_price,
            'entry_time': self.entry_time.isoformat(),
            'exit_time': self.exit_time.isoformat(),
            'pnl': self.pnl,
            'pnl_pct': self.pnl_pct,
            'commission': self.commission,
            'hold_time_hours': self.hold_time.total_seconds() / 3600,
            'signal_id': self.signal_id,
            'strategy_name': self.strategy_name
        }


@dataclass
class PortfolioSnapshot:
    """Portfolio snapshot at a point in time"""
    timestamp: datetime
    equity: float
    cash: float
    positions_value: float
    daily_pnl: float
    total_pnl: float
    drawdown: float
    positions: Dict[str, Dict]


class PortfolioTracker:
    """Track portfolio performance and analytics"""
    
    def __init__(self, starting_cash: float = 100000):
        self.starting_cash = starting_cash
        self.cash = starting_cash
        self.equity = starting_cash
        self.peak_equity = starting_cash
        self.max_drawdown = 0.0
        
        # Position tracking
        self.positions: Dict[str, Dict] = {}  # symbol -> {qty, avg_price, entry_time, etc.}
        
        # Trade history
        self.trades: List[Trade] = []
        self.open_trades: Dict[str, Dict] = {}  # symbol -> entry info
        
        # Equity curve
        self.equity_curve: List[PortfolioSnapshot] = []
        self.last_snapshot_time: Optional[datetime] = None
        
        # Performance by symbol
        self.symbol_performance: Dict[str, Dict] = defaultdict(lambda: {
            'trades': 0, 'wins': 0, 'losses': 0, 'total_pnl': 0.0,
            'total_commission': 0.0, 'avg_hold_time': 0.0
        })
        
        # Performance by strategy
        self.strategy_performance: Dict[str, Dict] = defaultdict(lambda: {
            'trades': 0, 'wins': 0, 'losses': 0, 'total_pnl': 0.0,
            'avg_return': 0.0
        })
    
    def record_buy(
        self, 
        symbol: str, 
        quantity: int, 
        price: float, 
        commission: float,
        timestamp: datetime = None,
        signal_id: int = None,
        strategy_name: str = ""
    ) -> None:
        """Record a buy trade"""
        timestamp = timestamp or datetime.now()
        
        # Update cash
        cost = quantity * price + commission
        self.cash -= cost
        
        # Update position
        if symbol not in self.positions:
            self.positions[symbol] = {
                'quantity': 0,
                'avg_price': 0.0,
                'entry_time': timestamp,
                'total_commission': 0.0
            }
        
        pos = self.positions[symbol]
        
        if pos['quantity'] >= 0:
            # Adding to long position
            total_cost = pos['quantity'] * pos['avg_price'] + quantity * price
            pos['quantity'] += quantity
            pos['avg_price'] = total_cost / pos['quantity'] if pos['quantity'] > 0 else 0
        else:
            # Covering short position
            close_qty = min(abs(pos['quantity']), quantity)
            pnl = close_qty * (pos['avg_price'] - price) - commission * (close_qty / quantity)
            self._close_trade(symbol, 'SELL', close_qty, pos['avg_price'], price, 
                            pos['entry_time'], timestamp, pnl, commission * (close_qty / quantity),
                            signal_id, strategy_name)
            pos['quantity'] += quantity
            if pos['quantity'] > 0:
                # Flipped to long
                pos['avg_price'] = price
                pos['entry_time'] = timestamp
            else:
                pos['avg_price'] = pos['avg_price']
        
        pos['total_commission'] += commission
        self._update_equity(price)
    
    def record_sell(
        self, 
        symbol: str, 
        quantity: int, 
        price: float, 
        commission: float,
        timestamp: datetime = None,
        signal_id: int = None,
        strategy_name: str = ""
    ) -> None:
        """Record a sell trade"""
        timestamp = timestamp or datetime.now()
        
        # Update cash
        proceeds = quantity * price - commission
        self.cash += proceeds
        
        # Update position
        if symbol not in self.positions:
            self.positions[symbol] = {
                'quantity': 0,
                'avg_price': 0.0,
                'entry_time': timestamp,
                'total_commission': 0.0
            }
        
        pos = self.positions[symbol]
        
        if pos['quantity'] <= 0:
            # Adding to short position
            total_cost = abs(pos['quantity']) * pos['avg_price'] + quantity * price
            pos['quantity'] -= quantity
            pos['avg_price'] = total_cost / abs(pos['quantity']) if pos['quantity'] != 0 else 0
        else:
            # Closing long position
            close_qty = min(pos['quantity'], quantity)
            pnl = close_qty * (price - pos['avg_price']) - commission * (close_qty / quantity)
            self._close_trade(symbol, 'BUY', close_qty, pos['avg_price'], price,
                            pos['entry_time'], timestamp, pnl, commission * (close_qty / quantity),
                            signal_id, strategy_name)
            pos['quantity'] -= quantity
            if pos['quantity'] < 0:
                # Flipped to short
                pos['avg_price'] = price
                pos['entry_time'] = timestamp
        
        pos['total_commission'] += commission
        self._update_equity(price)
    
    def _close_trade(
        self,
        symbol: str,
        exit_side: str,
        quantity: int,
        entry_price: float,
        exit_price: float,
        entry_time: datetime,
        exit_time: datetime,
        pnl: float,
        commission: float,
        signal_id: int = None,
        strategy_name: str = ""
    ) -> None:
        """Record a completed trade"""
        pnl_pct = (exit_price - entry_price) / entry_price * 100 if entry_side == 'BUY' else (entry_price - exit_price) / entry_price * 100
        entry_side = 'BUY' if exit_side == 'SELL' else 'SELL'
        
        trade = Trade(
            trade_id=f"{symbol}_{exit_time.strftime('%Y%m%d_%H%M%S')}",
            symbol=symbol,
            side=entry_side,
            quantity=quantity,
            entry_price=entry_price,
            exit_price=exit_price,
            entry_time=entry_time,
            exit_time=exit_time,
            pnl=pnl,
            pnl_pct=pnl_pct,
            commission=commission,
            hold_time=exit_time - entry_time,
            signal_id=signal_id,
            strategy_name=strategy_name
        )
        
        self.trades.append(trade)
        
        # Update symbol performance
        perf = self.symbol_performance[symbol]
        perf['trades'] += 1
        perf['total_pnl'] += pnl
        perf['total_commission'] += commission
        if pnl > 0:
            perf['wins'] += 1
        else:
            perf['losses'] += 1
        perf['avg_hold_time'] = (
            (perf['avg_hold_time'] * (perf['trades'] - 1) + trade.hold_time.total_seconds()) 
            / perf['trades']
        )
        
        # Update strategy performance
        if strategy_name:
            strat_perf = self.strategy_performance[strategy_name]
            strat_perf['trades'] += 1
            strat_perf['total_pnl'] += pnl
            if pnl > 0:
                strat_perf['wins'] += 1
            else:
                strat_perf['losses'] += 1
            strat_perf['avg_return'] = (
                (strat_perf['avg_return'] * (strat_perf['trades'] - 1) + pnl_pct) 
                / strat_perf['trades']
            )
    
    def _update_equity(self, current_price: float = None) -> None:
        """Update equity and drawdown"""
        positions_value = 0
        for symbol, pos in self.positions.items():
            if pos['quantity'] != 0:
                price = current_price if symbol == current_price else pos['avg_price']
                positions_value += pos['quantity'] * price
        
        self.equity = self.cash + positions_value
        
        if self.equity > self.peak_equity:
            self.peak_equity = self.equity
        
        drawdown = (self.peak_equity - self.equity) / self.peak_equity * 100 if self.peak_equity > 0 else 0
        self.max_drawdown = max(self.max_drawdown, drawdown)
    
    def snapshot(self, prices: Dict[str, float] = None) -> PortfolioSnapshot:
        """Take portfolio snapshot"""
        prices = prices or {}
        
        positions_value = 0
        position_details = {}
        
        for symbol, pos in self.positions.items():
            if pos['quantity'] != 0:
                price = prices.get(symbol, pos['avg_price'])
                value = pos['quantity'] * price
                positions_value += value
                position_details[symbol] = {
                    'quantity': pos['quantity'],
                    'avg_price': pos['avg_price'],
                    'current_price': price,
                    'market_value': value,
                    'unrealized_pnl': pos['quantity'] * (price - pos['avg_price'])
                }
        
        snap = PortfolioSnapshot(
            timestamp=datetime.now(),
            equity=self.equity,
            cash=self.cash,
            positions_value=positions_value,
            daily_pnl=self.equity - self.starting_cash,  # Simplified
            total_pnl=self.equity - self.starting_cash,
            drawdown=(self.peak_equity - self.equity) / self.peak_equity * 100 if self.peak_equity > 0 else 0,
            positions=position_details
        )
        
        self.equity_curve.append(snap)
        self.last_snapshot_time = snap.timestamp
        
        # Keep last 10000 snapshots
        if len(self.equity_curve) > 10000:
            self.equity_curve = self.equity_curve[-10000:]
        
        return snap
    
    def get_performance_report(self) -> Dict:
        """Get comprehensive performance report"""
        if not self.trades:
            return self._empty_report()
        
        winning = [t for t in self.trades if t.pnl > 0]
        losing = [t for t in self.trades if t.pnl <= 0]
        
        total_trades = len(self.trades)
        win_rate = len(winning) / total_trades * 100
        
        gross_profit = sum(t.pnl for t in winning)
        gross_loss = abs(sum(t.pnl for t in losing))
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf')
        
        returns = [t.pnl_pct for t in self.trades]
        avg_return = statistics.mean(returns)
        std_return = statistics.stdev(returns) if len(returns) > 1 else 0
        sharpe = avg_return / std_return if std_return > 0 else 0
        
        # Best/Worst trades
        best_trade = max(self.trades, key=lambda t: t.pnl)
        worst_trade = min(self.trades, key=lambda t: t.pnl)
        
        # Average hold time
        avg_hold_hours = statistics.mean([t.hold_time.total_seconds() / 3600 for t in self.trades])
        
        # Monthly returns
        monthly_returns = self._calculate_monthly_returns()
        
        # Drawdown periods
        drawdown_periods = self._calculate_drawdown_periods()
        
        return {
            'summary': {
                'starting_cash': self.starting_cash,
                'current_equity': round(self.equity, 2),
                'total_pnl': round(self.equity - self.starting_cash, 2),
                'total_return_pct': round((self.equity - self.starting_cash) / self.starting_cash * 100, 2),
                'max_drawdown_pct': round(self.max_drawdown, 2),
                'current_drawdown_pct': round((self.peak_equity - self.equity) / self.peak_equity * 100 if self.peak_equity > 0 else 0, 2),
            },
            'trade_stats': {
                'total_trades': total_trades,
                'winning_trades': len(winning),
                'losing_trades': len(losing),
                'win_rate_pct': round(win_rate, 2),
                'profit_factor': round(profit_factor, 2),
                'avg_return_pct': round(avg_return, 2),
                'std_return_pct': round(std_return, 2),
                'sharpe_ratio': round(sharpe, 2),
                'avg_hold_hours': round(avg_hold_hours, 1),
                'best_trade': best_trade.to_dict(),
                'worst_trade': worst_trade.to_dict(),
            },
            'by_symbol': {
                sym: {
                    'trades': perf['trades'],
                    'wins': perf['wins'],
                    'losses': perf['losses'],
                    'win_rate_pct': round(perf['wins'] / perf['trades'] * 100, 2) if perf['trades'] > 0 else 0,
                    'total_pnl': round(perf['total_pnl'], 2),
                    'total_commission': round(perf['total_commission'], 2),
                    'net_pnl': round(perf['total_pnl'] - perf['total_commission'], 2),
                    'avg_hold_hours': round(perf['avg_hold_time'] / 3600, 1)
                }
                for sym, perf in self.symbol_performance.items()
            },
            'by_strategy': {
                name: {
                    'trades': perf['trades'],
                    'wins': perf['wins'],
                    'losses': perf['losses'],
                    'win_rate_pct': round(perf['wins'] / perf['trades'] * 100, 2) if perf['trades'] > 0 else 0,
                    'total_pnl': round(perf['total_pnl'], 2),
                    'avg_return_pct': round(perf['avg_return'], 2)
                }
                for name, perf in self.strategy_performance.items()
            },
            'monthly_returns': monthly_returns,
            'drawdown_periods': drawdown_periods,
            'equity_curve': [
                {'timestamp': s.timestamp.isoformat(), 'equity': round(s.equity, 2)}
                for s in self.equity_curve[-500:]  # Last 500 points
            ]
        }
    
    def _empty_report(self) -> Dict:
        return {
            'summary': {
                'starting_cash': self.starting_cash,
                'current_equity': self.equity,
                'total_pnl': 0,
                'total_return_pct': 0,
                'max_drawdown_pct': 0,
                'current_drawdown_pct': 0
            },
            'trade_stats': {
                'total_trades': 0, 'winning_trades': 0, 'losing_trades': 0,
                'win_rate_pct': 0, 'profit_factor': 0, 'avg_return_pct': 0,
                'std_return_pct': 0, 'sharpe_ratio': 0, 'avg_hold_hours': 0
            },
            'by_symbol': {},
            'by_strategy': {},
            'monthly_returns': {},
            'drawdown_periods': [],
            'equity_curve': []
        }
    
    def _calculate_monthly_returns(self) -> Dict:
        """Calculate monthly returns from equity curve"""
        if len(self.equity_curve) < 2:
            return {}
        
        monthly = defaultdict(list)
        
        for snap in self.equity_curve:
            key = snap.timestamp.strftime('%Y-%m')
            monthly[key].append(snap.equity)
        
        result = {}
        for month, values in sorted(monthly.items()):
            if len(values) >= 2:
                start = values[0]
                end = values[-1]
                ret = (end - start) / start * 100
                result[month] = round(ret, 2)
        
        return result
    
    def _calculate_drawdown_periods(self) -> List[Dict]:
        """Calculate drawdown periods"""
        if len(self.equity_curve) < 2:
            return []
        
        periods = []
        in_drawdown = False
        peak = self.equity_curve[0].equity
        peak_time = self.equity_curve[0].timestamp
        valley = peak
        valley_time = peak_time
        
        for snap in self.equity_curve[1:]:
            if snap.equity > peak:
                # New peak
                if in_drawdown:
                    # End of drawdown
                    periods.append({
                        'start': peak_time.isoformat(),
                        'end': valley_time.isoformat(),
                        'recovery': snap.timestamp.isoformat(),
                        'peak': round(peak, 2),
                        'valley': round(valley, 2),
                        'drawdown_pct': round((peak - valley) / peak * 100, 2),
                        'duration_days': (valley_time - peak_time).days
                    })
                    in_drawdown = False
                peak = snap.equity
                peak_time = snap.timestamp
            elif snap.equity < valley:
                # Deeper drawdown
                valley = snap.equity
                valley_time = snap.timestamp
                in_drawdown = True
        
        # Handle ongoing drawdown
        if in_drawdown:
            periods.append({
                'start': peak_time.isoformat(),
                'end': valley_time.isoformat(),
                'recovery': None,
                'peak': round(peak, 2),
                'valley': round(valley, 2),
                'drawdown_pct': round((peak - valley) / peak * 100, 2),
                'duration_days': (valley_time - peak_time).days
            })
        
        return periods
    
    def get_current_positions(self, prices: Dict[str, float] = None) -> Dict:
        """Get current positions with P&L"""
        prices = prices or {}
        result = {}
        
        for symbol, pos in self.positions.items():
            if pos['quantity'] != 0:
                price = prices.get(symbol, pos['avg_price'])
                unrealized = pos['quantity'] * (price - pos['avg_price'])
                result[symbol] = {
                    'symbol': symbol,
                    'quantity': pos['quantity'],
                    'avg_price': pos['avg_price'],
                    'current_price': price,
                    'market_value': pos['quantity'] * price,
                    'unrealized_pnl': unrealized,
                    'unrealized_pnl_pct': (price - pos['avg_price']) / pos['avg_price'] * 100 if pos['avg_price'] > 0 else 0,
                    'entry_time': pos['entry_time'].isoformat(),
                    'total_commission': pos['total_commission']
                }
        
        return result


# Global portfolio tracker
portfolio_tracker = PortfolioTracker()