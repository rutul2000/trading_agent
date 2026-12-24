from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Any, Callable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
import asyncio
import json


class BrokerType(str, Enum):
    ZERODHA = "zerodha"
    UPSTOX = "upstox"
    ANGELONE = "angelone"
    FYERS = "fyers"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    SL = "SL"
    SL_M = "SL-M"


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(str, Enum):
    PENDING = "PENDING"
    OPEN = "OPEN"
    COMPLETE = "COMPLETE"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    PARTIAL = "PARTIAL"


class ProductType(str, Enum):
    CNC = "CNC"          # Cash and Carry (Delivery)
    MIS = "MIS"          # Margin Intraday Square-off
    NRML = "NRML"        # Normal (F&O overnight)
    CO = "CO"            # Cover Order
    BO = "BO"            # Bracket Order


class Exchange(str, Enum):
    NSE = "NSE"
    BSE = "BSE"
    NFO = "NFO"
    BFO = "BFO"
    CDS = "CDS"
    MCX = "MCX"
    BCD = "BCD"


@dataclass
class Instrument:
    token: int
    symbol: str
    name: str
    exchange: Exchange
    segment: str
    instrument_type: str  # EQ, FUT, OPT, CE, PE
    lot_size: int = 1
    tick_size: float = 0.05
    expiry: Optional[datetime] = None
    strike: Optional[float] = None
    is_active: bool = True


@dataclass
class Quote:
    symbol: str
    token: int
    ltp: float
    open: float
    high: float
    low: float
    close: float
    volume: int
    oi: Optional[int] = None
    change: float = 0.0
    change_pct: float = 0.0
    timestamp: datetime = None
    
    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now()


@dataclass
class Candle:
    symbol: str
    timeframe: str
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int


@dataclass
class Order:
    order_id: str
    symbol: str
    token: int
    side: OrderSide
    order_type: OrderType
    product: ProductType
    quantity: int
    price: float
    trigger_price: float = 0.0
    status: OrderStatus = OrderStatus.PENDING
    filled_quantity: int = 0
    pending_quantity: int = 0
    average_price: float = 0.0
    exchange: Exchange = Exchange.NSE
    tag: str = ""
    created_at: datetime = None
    updated_at: datetime = None
    
    def __post_init__(self):
        if self.created_at is None:
            self.created_at = datetime.now()
        if self.updated_at is None:
            self.updated_at = datetime.now()


@dataclass
class Position:
    symbol: str
    token: int
    exchange: Exchange
    product: ProductType
    quantity: int
    average_price: float
    ltp: float
    pnl: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    multiplier: int = 1


@dataclass
class Holding:
    symbol: str
    token: int
    exchange: Exchange
    quantity: int
    average_price: float
    ltp: float
    pnl: float
    day_change: float
    day_change_pct: float


@dataclass
class Funds:
    equity: Dict[str, float]
    commodity: Dict[str, float]
    available_cash: float
    used_margin: float
    total_margin: float


@dataclass
class OptionChainData:
    symbol: str
    expiry: datetime
    strike: float
    option_type: str  # CE or PE
    oi: int
    oi_change: int
    volume: int
    iv: float
    ltp: float
    bid: float
    ask: float
    bid_qty: int
    ask_qty: int
    delta: float
    gamma: float
    theta: float
    vega: float
    rho: float


@dataclass
class MarketDepth:
    symbol: str
    token: int
    bids: List[Dict[str, Any]]  # [{price, quantity, orders}]
    asks: List[Dict[str, Any]]
    timestamp: datetime


class BrokerBase(ABC):
    """Abstract base class for all broker implementations"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.is_connected = False
        self.access_token: Optional[str] = None
        self._ws_callbacks: Dict[str, List[Callable]] = {
            'tick': [],
            'order': [],
            'position': [],
            'depth': [],
        }
        self._ws_task: Optional[asyncio.Task] = None
        self._ws_connected = False
    
    # ==================== Connection Management ====================
    
    @abstractmethod
    async def connect(self) -> bool:
        """Establish connection to broker"""
        pass
    
    @abstractmethod
    async def disconnect(self) -> bool:
        """Disconnect from broker"""
        pass
    
    @abstractmethod
    async def is_session_valid(self) -> bool:
        """Check if current session is valid"""
        pass
    
    @abstractmethod
    async def refresh_session(self) -> bool:
        """Refresh/renew session token"""
        pass
    
    # ==================== Instrument Master ====================
    
    @abstractmethod
    async def fetch_instruments(self, exchange: Optional[Exchange] = None) -> List[Instrument]:
        """Download instrument master"""
        pass
    
    @abstractmethod
    def search_instruments(self, query: str, exchange: Optional[Exchange] = None) -> List[Instrument]:
        """Search instruments locally (after fetch_instruments)"""
        pass
    
    @abstractmethod
    def get_instrument(self, symbol: str, exchange: Exchange = Exchange.NSE) -> Optional[Instrument]:
        """Get instrument by symbol"""
        pass
    
    # ==================== Market Data (REST) ====================
    
    @abstractmethod
    async def get_quote(self, symbols: List[str], exchange: Exchange = Exchange.NSE) -> Dict[str, Quote]:
        """Get LTP/OHLC quote for symbols"""
        pass
    
    @abstractmethod
    async def get_ohlc(self, symbols: List[str], exchange: Exchange = Exchange.NSE) -> Dict[str, Dict]:
        """Get OHLC data for symbols"""
        pass
    
    @abstractmethod
    async def get_historical_data(
        self, 
        symbol: str, 
        timeframe: str, 
        from_date: datetime, 
        to_date: datetime,
        exchange: Exchange = Exchange.NSE
    ) -> List[Candle]:
        """Get historical candles"""
        pass
    
    @abstractmethod
    async def get_option_chain(
        self, 
        symbol: str, 
        expiry: datetime,
        exchange: Exchange = Exchange.NFO
    ) -> List[OptionChainData]:
        """Get option chain for symbol/expiry"""
        pass
    
    @abstractmethod
    async def get_market_depth(
        self, 
        symbol: str, 
        exchange: Exchange = Exchange.NSE
    ) -> MarketDepth:
        """Get market depth (order book)"""
        pass
    
    # ==================== WebSocket (Live Data) ====================
    
    @abstractmethod
    async def start_websocket(self) -> bool:
        """Start WebSocket connection for live data"""
        pass
    
    @abstractmethod
    async def stop_websocket(self) -> bool:
        """Stop WebSocket connection"""
        pass
    
    @abstractmethod
    async def subscribe(self, tokens: List[int], mode: str = "full") -> bool:
        """Subscribe to tokens (mode: ltp, quote, full)"""
        pass
    
    @abstractmethod
    async def unsubscribe(self, tokens: List[int]) -> bool:
        """Unsubscribe from tokens"""
        pass
    
    def on_tick(self, callback: Callable[[Dict], None]) -> None:
        """Register tick callback"""
        self._ws_callbacks['tick'].append(callback)
    
    def on_order_update(self, callback: Callable[[Order], None]) -> None:
        """Register order update callback"""
        self._ws_callbacks['order'].append(callback)
    
    def on_position_update(self, callback: Callable[[Position], None]) -> None:
        """Register position update callback"""
        self._ws_callbacks['position'].append(callback)
    
    def on_depth_update(self, callback: Callable[[MarketDepth], None]) -> None:
        """Register market depth callback"""
        self._ws_callbacks['depth'].append(callback)
    
    def _emit_tick(self, data: Dict) -> None:
        for cb in self._ws_callbacks['tick']:
            try:
                cb(data)
            except Exception as e:
                print(f"Tick callback error: {e}")
    
    def _emit_order(self, order: Order) -> None:
        for cb in self._ws_callbacks['order']:
            try:
                cb(order)
            except Exception as e:
                print(f"Order callback error: {e}")
    
    def _emit_position(self, position: Position) -> None:
        for cb in self._ws_callbacks['position']:
            try:
                cb(position)
            except Exception as e:
                print(f"Position callback error: {e}")
    
    def _emit_depth(self, depth: MarketDepth) -> None:
        for cb in self._ws_callbacks['depth']:
            try:
                cb(depth)
            except Exception as e:
                print(f"Depth callback error: {e}")
    
    # ==================== Order Management ====================
    
    @abstractmethod
    async def place_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: int,
        order_type: OrderType = OrderType.MARKET,
        product: ProductType = ProductType.MIS,
        price: float = 0.0,
        trigger_price: float = 0.0,
        exchange: Exchange = Exchange.NSE,
        tag: str = "",
        validity: str = "DAY",
        variety: str = "regular"
    ) -> Order:
        """Place an order"""
        pass
    
    @abstractmethod
    async def modify_order(
        self,
        order_id: str,
        quantity: Optional[int] = None,
        price: Optional[float] = None,
        trigger_price: Optional[float] = None,
        order_type: Optional[OrderType] = None
    ) -> Order:
        """Modify an order"""
        pass
    
    @abstractmethod
    async def cancel_order(self, order_id: str, variety: str = "regular") -> bool:
        """Cancel an order"""
        pass
    
    @abstractmethod
    async def get_order_history(self, order_id: str) -> List[Order]:
        """Get order history"""
        pass
    
    @abstractmethod
    async def get_orders(self) -> List[Order]:
        """Get all orders for the day"""
        pass
    
    @abstractmethod
    async def get_trades(self, order_id: Optional[str] = None) -> List[Dict]:
        """Get trades/executions"""
        pass
    
    # ==================== Portfolio ====================
    
    @abstractmethod
    async def get_positions(self) -> List[Position]:
        """Get current positions"""
        pass
    
    @abstractmethod
    async def get_holdings(self) -> List[Holding]:
        """Get holdings (delivery)"""
        pass
    
    @abstractmethod
    async def get_funds(self) -> Funds:
        """Get funds/margins"""
        pass
    
    # ==================== Utilities ====================
    
    @abstractmethod
    def get_broker_type(self) -> BrokerType:
        """Return broker type"""
        pass
    
    @property
    @abstractmethod
    def broker_name(self) -> str:
        """Human readable broker name"""
        pass
    
    def get_supported_timeframes(self) -> List[str]:
        """Return supported timeframes for historical data"""
        return ["1minute", "3minute", "5minute", "10minute", "15minute", 
                "30minute", "60minute", "day"]
    
    def timeframe_to_seconds(self, timeframe: str) -> int:
        """Convert timeframe string to seconds"""
        tf_map = {
            "1minute": 60,
            "3minute": 180,
            "5minute": 300,
            "10minute": 600,
            "15minute": 900,
            "30minute": 1800,
            "60minute": 3600,
            "day": 86400,
        }
        return tf_map.get(timeframe, 300)


class BrokerRegistry:
    """Registry for broker implementations"""
    
    _brokers: Dict[BrokerType, type] = {}
    _instances: Dict[str, BrokerBase] = {}
    
    @classmethod
    def register(cls, broker_type: BrokerType, broker_class: type) -> None:
        cls._brokers[broker_type] = broker_class
    
    @classmethod
    def create(cls, broker_type: BrokerType, config: Dict[str, Any]) -> BrokerBase:
        if broker_type not in cls._brokers:
            raise ValueError(f"Broker {broker_type} not registered")
        broker_class = cls._brokers[broker_type]
        instance = broker_class(config)
        cls._instances[broker_type.value] = instance
        return instance
    
    @classmethod
    def get(cls, broker_type: BrokerType) -> Optional[BrokerBase]:
        return cls._instances.get(broker_type.value)
    
    @classmethod
    def get_all(cls) -> Dict[str, BrokerBase]:
        return cls._instances.copy()
    
    @classmethod
    def remove(cls, broker_type: BrokerType) -> None:
        if broker_type.value in cls._instances:
            del cls._instances[broker_type.value]
    
    @classmethod
    def list_registered(cls) -> List[BrokerType]:
        return list(cls._brokers.keys())