"""
Paper Trading Execution Engine
"""
import logging
import uuid
from datetime import datetime, date
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum
from collections import defaultdict
import asyncio

from app.db import get_connection, now_ts, json_dumps, json_loads
from app.config import settings
from app.strategies import StrategySignal, SignalAction

logger = logging.getLogger(__name__)


class OrderStatus(Enum):
    PENDING = "PENDING"
    FILLED = "FILLED"
    PARTIAL = "PARTIAL"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class OrderSide(Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP = "STOP"
    STOP_LIMIT = "STOP_LIMIT"


@dataclass
class PaperOrder:
    """Paper trading order"""
    id: str
    signal_id: Optional[int]
    symbol: str
    side: OrderSide
    order_type: OrderType
    quantity: int
    price: float
    stop_price: Optional[float] = None
    limit_price: Optional[float] = None
    status: OrderStatus = OrderStatus.PENDING
    filled_quantity: int = 0
    avg_fill_price: float = 0.0
    commission: float = 0.0
    created_at: datetime = field(default_factory=datetime.now)
    filled_at: Optional[datetime] = None
    expiry: Optional[datetime] = None
    tag: str = ""
    
    def to_dict(self) -> Dict:
        return {
            'id': self.id,
            'signal_id': self.signal_id,
            'symbol': self.symbol,
            'side': self.side.value,
            'order_type': self.order_type.value,
            'quantity': self.quantity,
            'price': self.price,
            'stop_price': self.stop_price,
            'limit_price': self.limit_price,
            'status': self.status.value,
            'filled_quantity': self.filled_quantity,
            'avg_fill_price': self.avg_fill_price,
            'commission': self.commission,
            'created_at': self.created_at.isoformat(),
            'filled_at': self.filled_at.isoformat() if self.filled_at else None,
            'expiry': self.expiry.isoformat() if self.expiry else None,
            'tag': self.tag
        }


@dataclass
class PaperPosition:
    """Paper trading position"""
    symbol: str
    quantity: int = 0
    avg_price: float = 0.0
    current_price: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    total_commission: float = 0.0
    opened_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    @property
    def market_value(self) -> float:
        return self.quantity * self.current_price
    
    @property
    def total_pnl(self) -> float:
        return self.unrealized_pnl + self.realized_pnl
    
    def to_dict(self) -> Dict:
        return {
            'symbol': self.symbol,
            'quantity': self.quantity,
            'avg_price': self.avg_price,
            'current_price': self.current_price,
            'market_value': self.market_value,
            'unrealized_pnl': self.unrealized_pnl,
            'realized_pnl': self.realized_pnl,
            'total_pnl': self.total_pnl,
            'total_commission': self.total_commission,
            'opened_at': self.opened_at.isoformat() if self.opened_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


@dataclass
class AccountState:
    """Paper trading account state"""
    cash: float
    equity: float
    used_margin: float
    available_margin: float
    total_pnl: float
    daily_pnl: float
    max_drawdown: float
    peak_equity: float
    positions: Dict[str, PaperPosition]
    orders: List[PaperOrder]
    
    def to_dict(self) -> Dict:
        return {
            'cash': self.cash,
            'equity': self.equity,
            'used_margin': self.used_margin,
            'available_margin': self.available_margin,
            'total_pnl': self.total_pnl,
            'daily_pnl': self.daily_pnl,
            'max_drawdown': self.max_drawdown,
            'peak_equity': self.peak_equity,
            'positions': {k: v.to_dict() for k, v in self.positions.items()},
            'orders': [o.to_dict() for o in self.orders],
            'position_count': len(self.positions)
        }


class PaperExecutionEngine:
    """Paper trading execution engine"""
    
    def __init__(self, starting_cash: float = None):
        self.starting_cash = starting_cash or settings.default_starting_cash
        self.cash = self.starting_cash
        self.equity = self.starting_cash
        self.peak_equity = self.starting_cash
        self.max_drawdown = 0.0
        self.daily_pnl = 0.0
        self.day_start_equity = self.starting_cash
        
        self.positions: Dict[str, PaperPosition] = {}
        self.orders: List[PaperOrder] = []
        self.order_history: List[PaperOrder] = []
        self.trade_history: List[Dict] = []
        
        self.commission_rate = 0.0003  # 0.03% per side
        self.min_commission = 20.0  # Minimum ₹20
        self.slippage_bps = 2  # 2 basis points slippage
        
        # Risk limits
        self.max_position_size_pct = settings.default_max_position_size_pct / 100
        self.max_daily_loss_pct = settings.default_max_daily_loss_pct / 100
        self.max_portfolio_risk_pct = settings.default_max_portfolio_risk_pct / 100
        
        # Load state from database
        self._load_state()
    
    def _load_state(self) -> None:
        """Load state from database"""
        try:
            with get_connection() as con:
                # Load positions
                rows = con.execute('SELECT * FROM positions').fetchall()
                for row in rows:
                    self.positions[row['symbol']] = PaperPosition(
                        symbol=row['symbol'],
                        quantity=row['quantity'],
                        avg_price=row['average_price'],
                        updated_at=datetime.fromtimestamp(row['updated_at'])
                    )
                
                # Load recent orders
                rows = con.execute(
                    'SELECT * FROM orders WHERE status IN (?, ?) ORDER BY created_at DESC LIMIT 100',
                    (OrderStatus.PENDING.value, OrderStatus.FILLED.value)
                ).fetchall()
                for row in rows:
                    order = PaperOrder(
                        id=row['id'] if 'id' in row.keys() else str(uuid.uuid4()),
                        signal_id=row['signal_id'],
                        symbol=row['symbol'],
                        side=OrderSide(row['side']),
                        order_type=OrderType(row['order_type']),
                        quantity=row['quantity'],
                        price=row['price'],
                        status=OrderStatus(row['status']),
                        created_at=datetime.fromtimestamp(row['created_at'])
                    )
                    self.orders.append(order)
                
                # Calculate equity
                self._update_equity()
                
        except Exception as e:
            logger.error(f"Failed to load paper trading state: {e}")
    
    def _save_state(self) -> None:
        """Save state to database"""
        try:
            with get_connection() as con:
                # Save positions
                for symbol, pos in self.positions.items():
                    if pos.quantity != 0:
                        con.execute(
                            '''INSERT OR REPLACE INTO positions 
                               (symbol, quantity, average_price, updated_at)
                               VALUES (?, ?, ?, ?)''',
                            (symbol, pos.quantity, pos.avg_price, now_ts())
                        )
                    else:
                        con.execute('DELETE FROM positions WHERE symbol = ?', (symbol,))
                
                # Save orders (recent)
                for order in self.orders[-100:]:
                    con.execute(
                        '''INSERT OR REPLACE INTO orders 
                           (id, signal_id, symbol, side, quantity, order_type, price, status, 
                            filled_quantity, avg_fill_price, commission, created_at, filled_at, tag)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                        (order.id, order.signal_id, order.symbol, order.side.value,
                         order.quantity, order.order_type.value, order.price, order.status.value,
                         order.filled_quantity, order.avg_fill_price, order.commission,
                         int(order.created_at.timestamp()),
                         int(order.filled_at.timestamp()) if order.filled_at else None,
                         order.tag)
                    )
                
                con.commit()
                
        except Exception as e:
            logger.error(f"Failed to save paper trading state: {e}")
    
    def _update_equity(self) -> None:
        """Update account equity"""
        position_value = sum(pos.market_value for pos in self.positions.values())
        self.equity = self.cash + position_value
        
        # Update peak and drawdown
        if self.equity > self.peak_equity:
            self.peak_equity = self.equity
        
        drawdown = (self.peak_equity - self.equity) / self.peak_equity * 100
        self.max_drawdown = max(self.max_drawdown, drawdown)
        
        # Daily P&L
        self.daily_pnl = self.equity - self.day_start_equity
    
    def get_account_state(self) -> AccountState:
        """Get current account state"""
        self._update_equity()
        return AccountState(
            cash=self.cash,
            equity=self.equity,
            used_margin=sum(abs(pos.quantity * pos.avg_price) for pos in self.positions.values()),
            available_margin=self.cash,
            total_pnl=self.equity - self.starting_cash,
            daily_pnl=self.daily_pnl,
            max_drawdown=self.max_drawdown,
            peak_equity=self.peak_equity,
            positions=self.positions.copy(),
            orders=self.orders.copy()
        )
    
    def place_order(
        self,
        signal: StrategySignal,
        quantity: int = None,
        order_type: OrderType = OrderType.MARKET,
        price: float = None,
        stop_price: float = None,
        limit_price: float = None,
        tag: str = ""
    ) -> PaperOrder:
        """Place a paper order"""
        
        # Validate
        if not self._validate_order(signal, quantity):
            raise ValueError("Order validation failed")
        
        # Determine quantity
        if quantity is None:
            quantity = signal.quantity or self._calculate_quantity(signal)
        
        if quantity <= 0:
            raise ValueError("Invalid quantity")
        
        # Determine price
        fill_price = price or signal.price
        
        # Apply slippage for market orders
        if order_type == OrderType.MARKET:
            slippage = fill_price * self.slippage_bps / 10000
            if signal.action == SignalAction.BUY:
                fill_price += slippage
            else:
                fill_price -= slippage
        
        # Create order
        order = PaperOrder(
            id=str(uuid.uuid4())[:12],
            signal_id=getattr(signal, 'signal_id', None),
            symbol=signal.symbol,
            side=OrderSide.BUY if signal.action in [SignalAction.BUY, SignalAction.CLOSE_SHORT] else OrderSide.SELL,
            order_type=order_type,
            quantity=quantity,
            price=fill_price,
            stop_price=stop_price or signal.stop_loss,
            limit_price=limit_price,
            tag=tag or signal.reason[:50]
        )
        
        # Execute immediately for market orders
        if order_type == OrderType.MARKET:
            self._fill_order(order, fill_price)
        else:
            self.orders.append(order)
        
        self._save_state()
        return order
    
    def _validate_order(self, signal: StrategySignal, quantity: int = None) -> bool:
        """Validate order against risk limits"""
        
        # Check daily loss limit
        if self.daily_pnl < -self.equity * self.max_daily_loss_pct:
            logger.warning(f"Daily loss limit reached: {self.daily_pnl:.2f}")
            return False
        
        # Check portfolio risk
        if quantity:
            position_value = quantity * signal.price
            if position_value > self.equity * self.max_position_size_pct:
                logger.warning(f"Position size exceeds limit: {position_value:.2f} > {self.equity * self.max_position_size_pct:.2f}")
                return False
        
        # Check cash availability
        if signal.action == SignalAction.BUY:
            est_cost = (quantity or 1) * signal.price * 1.001  # With buffer
            if est_cost > self.cash:
                logger.warning(f"Insufficient cash: {est_cost:.2f} > {self.cash:.2f}")
                return False
        
        return True
    
    def _calculate_quantity(self, signal: StrategySignal) -> int:
        """Calculate position size based on risk"""
        risk_per_trade = 0.01  # 1% per trade
        risk_amount = self.equity * risk_per_trade
        
        stop_loss = signal.stop_loss or (signal.price * 0.98 if signal.action == SignalAction.BUY else signal.price * 1.02)
        risk_per_share = abs(signal.price - stop_loss)
        
        if risk_per_share <= 0:
            return 0
        
        qty = int(risk_amount / risk_per_share)
        
        # Apply max position size
        max_qty = int(self.equity * self.max_position_size_pct / signal.price)
        qty = min(qty, max_qty)
        
        # Ensure we have cash
        max_affordable = int(self.cash * 0.95 / signal.price)
        qty = min(qty, max_affordable)
        
        return max(qty, 1)
    
    def _fill_order(self, order: PaperOrder, fill_price: float) -> None:
        """Fill an order"""
        
        # Calculate commission
        turnover = order.quantity * fill_price
        commission = max(turnover * self.commission_rate, self.min_commission)
        
        order.filled_quantity = order.quantity
        order.avg_fill_price = fill_price
        order.commission = commission
        order.status = OrderStatus.FILLED
        order.filled_at = datetime.now()
        
        # Update cash
        if order.side == OrderSide.BUY:
            cost = order.quantity * fill_price + commission
            self.cash -= cost
        else:
            proceeds = order.quantity * fill_price - commission
            self.cash += proceeds
        
        # Update position
        self._update_position(order)
        
        # Record trade
        self.trade_history.append({
            'order_id': order.id,
            'symbol': order.symbol,
            'side': order.side.value,
            'quantity': order.quantity,
            'price': fill_price,
            'commission': commission,
            'timestamp': order.filled_at.isoformat(),
            'signal_id': order.signal_id
        })
        
        # Move to history
        self.order_history.append(order)
        
        # Update equity
        self._update_equity()
    
    def _update_position(self, order: PaperOrder) -> None:
        """Update position after fill"""
        
        symbol = order.symbol
        qty = order.quantity if order.side == OrderSide.BUY else -order.quantity
        fill_price = order.avg_fill_price
        
        if symbol not in self.positions:
            self.positions[symbol] = PaperPosition(symbol=symbol)
        
        pos = self.positions[symbol]
        
        if pos.quantity == 0:
            # New position
            pos.quantity = qty
            pos.avg_price = fill_price
            pos.opened_at = datetime.now()
        elif (pos.quantity > 0 and qty > 0) or (pos.quantity < 0 and qty < 0):
            # Adding to position
            total_cost = pos.quantity * pos.avg_price + qty * fill_price
            pos.quantity += qty
            pos.avg_price = total_cost / pos.quantity if pos.quantity != 0 else 0
        else:
            # Reducing/closing position
            closing_qty = min(abs(pos.quantity), abs(qty))
            pnl = closing_qty * (fill_price - pos.avg_price) * (1 if pos.quantity > 0 else -1)
            pos.realized_pnl += pnl - order.commission
            pos.quantity += qty
            
            if pos.quantity == 0:
                pos.avg_price = 0
                pos.opened_at = None
        
        pos.updated_at = datetime.now()
        pos.total_commission += order.commission
        
        # Remove zero positions
        if pos.quantity == 0:
            del self.positions[symbol]
    
    def cancel_order(self, order_id: str) -> bool:
        """Cancel a pending order"""
        for order in self.orders:
            if order.id == order_id and order.status == OrderStatus.PENDING:
                order.status = OrderStatus.CANCELLED
                self.order_history.append(order)
                self.orders.remove(order)
                self._save_state()
                return True
        return False
    
    def update_prices(self, prices: Dict[str, float]) -> None:
        """Update current prices for mark-to-market"""
        for symbol, price in prices.items():
            if symbol in self.positions:
                pos = self.positions[symbol]
                pos.current_price = price
                pos.unrealized_pnl = pos.quantity * (price - pos.avg_price)
        
        self._update_equity()
    
    def check_stop_losses(self, prices: Dict[str, float]) -> List[PaperOrder]:
        """Check and execute stop losses"""
        executed = []
        
        for symbol, pos in list(self.positions.items()):
            if symbol not in prices:
                continue
            
            current_price = prices[symbol]
            
            # Check if we have a stop loss order
            for order in self.orders:
                if (order.symbol == symbol and 
                    order.status == OrderStatus.PENDING and
                    order.order_type in [OrderType.STOP, OrderType.STOP_LIMIT]):
                    
                    if order.side == OrderSide.SELL and current_price <= order.stop_price:
                        # Stop loss triggered
                        self._fill_order(order, order.stop_price)
                        executed.append(order)
                    elif order.side == OrderSide.BUY and current_price >= order.stop_price:
                        self._fill_order(order, order.stop_price)
                        executed.append(order)
        
        if executed:
            self._save_state()
        
        return executed
    
    def check_take_profits(self, prices: Dict[str, float]) -> List[PaperOrder]:
        """Check and execute take profits"""
        executed = []
        
        for order in self.orders:
            if order.status != OrderStatus.PENDING:
                continue
            
            if order.symbol not in prices:
                continue
            
            current_price = prices[order.symbol]
            
            # Check limit orders (take profits)
            if order.order_type == OrderType.LIMIT:
                if order.side == OrderSide.SELL and current_price >= order.limit_price:
                    self._fill_order(order, order.limit_price)
                    executed.append(order)
                elif order.side == OrderSide.BUY and current_price <= order.limit_price:
                    self._fill_order(order, order.limit_price)
                    executed.append(order)
        
        if executed:
            self._save_state()
        
        return executed
    
    def get_performance_metrics(self) -> Dict:
        """Get performance metrics"""
        if not self.trade_history:
            return {}
        
        trades = self.trade_history
        winning = [t for t in trades if self._is_winning_trade(t)]
        losing = [t for t in trades if not self._is_winning_trade(t)]
        
        total_trades = len(trades)
        win_rate = len(winning) / total_trades if total_trades > 0 else 0
        
        gross_profit = sum(t.get('pnl', 0) for t in winning)
        gross_loss = abs(sum(t.get('pnl', 0) for t in losing))
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf')
        
        returns = [t.get('return_pct', 0) for t in trades]
        avg_return = sum(returns) / len(returns) if returns else 0
        
        # Sharpe ratio (simplified)
        import statistics
        sharpe = avg_return / statistics.stdev(returns) if len(returns) > 1 and statistics.stdev(returns) > 0 else 0
        
        return {
            'total_trades': total_trades,
            'winning_trades': len(winning),
            'losing_trades': len(losing),
            'win_rate': round(win_rate * 100, 2),
            'profit_factor': round(profit_factor, 2),
            'avg_return_pct': round(avg_return, 2),
            'sharpe_ratio': round(sharpe, 2),
            'total_pnl': round(self.equity - self.starting_cash, 2),
            'total_return_pct': round((self.equity - self.starting_cash) / self.starting_cash * 100, 2),
            'max_drawdown': round(self.max_drawdown, 2),
            'current_equity': round(self.equity, 2),
            'cash': round(self.cash, 2)
        }
    
    def _is_winning_trade(self, trade: Dict) -> bool:
        """Determine if a trade was winning"""
        # Simplified - would need entry/exit pairing
        return trade.get('pnl', 0) > 0
    
    def reset_day(self) -> None:
        """Reset daily metrics (call at market open)"""
        self.day_start_equity = self.equity
        self.daily_pnl = 0.0


# Global paper engine instance
paper_engine = PaperExecutionEngine()