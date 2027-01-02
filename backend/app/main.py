"""
Main FastAPI Application - Multi-Broker Trading Platform
"""
import json
import random
import time
import os
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Dict, Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
import logging
logger = logging.getLogger(__name__)
from pydantic import BaseModel, Field
from contextlib import asynccontextmanager

from .db import init_db, get_connection, now_ts, get_setting, set_setting, json_dumps, json_loads
from .logic import line_price, crossed, strategy_signal, ai_review, risk_check
from .config import settings
from .brokers.factory import broker_factory, BrokerType
from .brokers.base import Exchange
from .data.manager import data_manager, TickData
from .analysis.technical.indicators import TechnicalIndicators, compute_indicators, dataframe_from_candles
from .analysis.fundamental.ratios import analyze_fundamentals
from .analysis.options.greeks import analyze_option_chain
from .analysis.market_breadth.advance_decline import analyze_breadth
from .analysis.sentiment.news import analyze_news_sentiment
from .analysis.composite.scorer import compute_composite_score
from .strategies import StrategyRegistry, StrategyConfig, StrategyType, SignalAction
from .execution import paper_engine, risk_manager, portfolio_tracker
from .scheduler import trading_scheduler
from .routes.daily_suggestions import router as daily_suggestions_router
from .routes.kite_cli import router as kite_cli_router
from .data.kite_cli_ingestion import kite_cli_ingestion
from .routes.market_data_ingestion import router as market_data_ingestion_router
from .routes.strategy_engines import router as strategy_engines_router
from .routes.quantitative import router as quantitative_router
from .routes.portfolio_risk import router as portfolio_risk_router
from .routes.futures_intelligence import router as futures_intelligence_router
from .routes.market_intelligence import router as market_intelligence_router
from .routes.options_contracts import router as options_contracts_router
from .strategy_engines.candle_quality import validate_candle_ohlcv
from .strategy_engines.experiment_registry import ensure_registry_schema


# ==================== Lifespan ====================

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    init_db()
    ensure_registry_schema()
    seed_demo()
    
    # Start scheduler
    trading_scheduler.start()
    
    # Start data manager. Kite access tokens are intentionally kept in memory only.
    global main_loop
    main_loop = asyncio.get_running_loop()
    await data_manager.start()
    
    yield
    
    # Shutdown managed CLI child processes before stopping shared data services.
    kite_cli_ingestion.stop()
    trading_scheduler.stop()
    await data_manager.stop()
    main_loop = None


app = FastAPI(
    title='AI Trading Platform',
    version='2.0.0',
    description='Multi-broker paper trading platform with comprehensive analysis',
    lifespan=lifespan
)

app.include_router(daily_suggestions_router)
app.include_router(kite_cli_router)
app.include_router(market_data_ingestion_router)
app.include_router(strategy_engines_router)
app.include_router(quantitative_router)
app.include_router(portfolio_risk_router)
app.include_router(futures_intelligence_router)
app.include_router(market_intelligence_router)
app.include_router(options_contracts_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*']
)


# ==================== Models ====================

class StrategyIn(BaseModel):
    name: str = 'EMA RSI Volume'
    symbol: str = 'RELIANCE'
    timeframe: str = '5minute'
    enabled: bool = True
    config: dict = Field(default_factory=lambda: {
        'ema_fast': 9, 'ema_slow': 21, 'rsi_period': 14,
        'rsi_buy': 55, 'rsi_sell': 45
    })

class TrendlineIn(BaseModel):
    name: str = 'My trendline'
    symbol: str = 'RELIANCE'
    timeframe: str = '5minute'
    t1: int
    p1: float
    t2: int
    p2: float
    crossing: str = 'below'
    action: str = 'BUY'
    trigger_mode: str = 'candle_close'
    buffer_pct: float = 0
    confirmation: str = 'none'
    enabled: bool = True

class EvaluateIn(BaseModel):
    symbol: str = 'RELIANCE'
    timeframe: str = '5minute'
    quantity: int = 1
    stop_pct: float = 1.0
    source: str = 'manual_test'

class SettingsIn(BaseModel):
    auto_execute: bool | None = None
    manual_pause: bool | None = None
    max_trade_risk_pct: float | None = None
    max_daily_loss_pct: float | None = None
    max_portfolio_risk_pct: float | None = None
    max_position_size_pct: float | None = None

class CandleIn(BaseModel):
    symbol: str = 'RELIANCE'
    timeframe: str = '5minute'
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0

class BrokerConnectIn(BaseModel):
    broker_type: str
    config: dict

class OrderIn(BaseModel):
    symbol: str
    side: str  # BUY/SELL
    quantity: int
    order_type: str = 'MARKET'
    price: float = 0
    stop_price: float = 0
    limit_price: float = 0
    tag: str = ""

class SignalIn(BaseModel):
    symbol: str
    timeframe: str
    action: str
    price: float
    confidence: float
    reason: str
    stop_loss: float = 0
    target: float = 0
    quantity: int = 0


# ==================== Helpers ====================

def now(): return int(time.time())

def seed_demo():
    with get_connection() as con:
        symbols = {'RELIANCE': 2500.0, 'INFY': 1550.0, 'TCS': 3800.0, 'HDFCBANK': 1650.0, 'NIFTY': 22000.0}
        frames = {'1minute': 60, '5minute': 300, '15minute': 900, 'day': 86400}
        for symbol, base in symbols.items():
            for timeframe, interval in frames.items():
                n = con.execute('SELECT COUNT(*) n FROM candles WHERE symbol=? AND timeframe=?', (symbol, timeframe)).fetchone()['n']
                if n: continue
                price = base
                start = now() - 120 * interval
                rows = []
                for i in range(120):
                    drift = 0.15 if i < 65 else -0.04
                    o = price
                    price = max(1, price + drift + random.uniform(-max(base * 0.0015, 0.5), max(base * 0.0015, 0.5)))
                    c = price
                    rows.append((symbol, timeframe, start + i * interval, o, max(o, c) + random.uniform(0.1, 1.5),
                               min(o, c) - random.uniform(0.1, 1.5), c, random.randint(5000, 18000)))
                con.executemany('INSERT OR IGNORE INTO candles VALUES(?,?,?,?,?,?,?,?)', rows)


# ==================== WebSocket Manager ====================

class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self.symbol_subscriptions: Dict[str, List[WebSocket]] = {}
    
    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
    
    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        for symbol, conns in self.symbol_subscriptions.items():
            if websocket in conns:
                conns.remove(websocket)
    
    async def send_personal_message(self, message: str, websocket: WebSocket):
        await websocket.send_text(message)
    
    async def broadcast(self, message: str):
        for conn in self.active_connections:
            try:
                await conn.send_text(message)
            except:
                pass
    
    async def broadcast_to_symbol(self, symbol: str, message: str):
        for conn in self.symbol_subscriptions.get(symbol, []):
            try:
                await conn.send_text(message)
            except:
                pass
    
    def subscribe(self, websocket: WebSocket, symbol: str):
        if symbol not in self.symbol_subscriptions:
            self.symbol_subscriptions[symbol] = []
        if websocket not in self.symbol_subscriptions[symbol]:
            self.symbol_subscriptions[symbol].append(websocket)
    
    def unsubscribe(self, websocket: WebSocket, symbol: str):
        if symbol in self.symbol_subscriptions and websocket in self.symbol_subscriptions[symbol]:
            self.symbol_subscriptions[symbol].remove(websocket)


manager = ConnectionManager()


# Register data manager callbacks
main_loop = None

def _on_tick(tick: TickData):
    """Forward ticks from KiteTicker's worker thread to the FastAPI event loop."""
    message = json.dumps({
        'type': 'tick',
        'data': {
            'symbol': tick.symbol,
            'price': tick.ltp,
            'volume': tick.volume,
            'timestamp': tick.timestamp.isoformat()
        }
    })
    if main_loop and not main_loop.is_closed():
        asyncio.run_coroutine_threadsafe(manager.broadcast_to_symbol(tick.symbol, message), main_loop)

import asyncio
data_manager.on_tick = _on_tick


# ==================== Routes ====================

@app.get('/api/health')
def health():
    return {
        'status': 'ok',
        'mode': 'paper_only',
        'live_execution_enabled': False,
        'version': '2.0.0',
        'brokers_connected': sum(1 for b in broker_factory.get_all_brokers().values() if b.is_connected)
    }



# --- Zerodha login and live market-data setup ---
@app.get('/api/brokers/zerodha/login')
async def zerodha_login():
    """Start the official Kite login flow; credentials remain backend-only."""
    if not settings.zerodha_api_key or not settings.zerodha_api_secret:
        raise HTTPException(400, 'Configure ZERODHA_API_KEY and ZERODHA_API_SECRET in backend/.env first')
    broker = broker_factory.create_broker(BrokerType.ZERODHA, {
        'api_key': settings.zerodha_api_key, 'api_secret': settings.zerodha_api_secret,
    })
    await broker.connect()
    if not getattr(broker, 'kite', None):
        raise HTTPException(502, 'Could not initialize Kite Connect')
    from fastapi.responses import RedirectResponse
    return RedirectResponse(broker.kite.login_url())


@app.get('/api/brokers/zerodha/callback')
async def zerodha_callback(request_token: str = Query(...)):
    """Exchange Kite's one-time request token, then start read-only market data."""
    broker = broker_factory.get_broker(BrokerType.ZERODHA)
    if broker is None:
        if not settings.zerodha_api_key or not settings.zerodha_api_secret:
            raise HTTPException(400, 'Zerodha API credentials are not configured')
        broker = broker_factory.create_broker(BrokerType.ZERODHA, {
            'api_key': settings.zerodha_api_key, 'api_secret': settings.zerodha_api_secret,
        })
        await broker.connect()
    from fastapi.responses import RedirectResponse
    frontend = settings.cors_origins[0] if settings.cors_origins else 'http://localhost:3000'
    try:
        if not await broker.complete_login(request_token):
            return RedirectResponse(frontend + '/?zerodha=login_failed')
        await broker.fetch_instruments()
        data_manager.attach_broker(broker)
        ws_ok = await broker.start_websocket()
        return RedirectResponse(frontend + ('/?zerodha=connected' if ws_ok else '/?zerodha=connected_ws_pending'))
    except Exception:
        logger.exception('Zerodha callback failed')
        return RedirectResponse(frontend + '/?zerodha=login_failed')


@app.get('/api/market/status')
async def market_data_status():
    broker = broker_factory.get_broker(BrokerType.ZERODHA)
    return {
        'provider': 'zerodha',
        'connected': bool(broker and broker.is_connected),
        'ws_connected': bool(broker and getattr(broker, '_ws_connected', False)),
        'instruments_loaded': len(getattr(broker, '_instruments_cache', {})) if broker else 0,
        'paper_trading': True, 'live_execution_enabled': False,
    }


@app.get('/api/market/instruments')
async def market_instruments(q: str = Query(..., min_length=1), exchange: Optional[str] = None):
    broker = broker_factory.get_broker(BrokerType.ZERODHA)
    if not broker or not broker.is_connected:
        raise HTTPException(409, 'Connect Zerodha before searching instruments')
    try:
        exch = Exchange(exchange.upper()) if exchange else None
    except ValueError:
        raise HTTPException(400, 'Unsupported exchange')
    results = broker.search_instruments(q, exch)
    return {'results': [
        {'symbol': f'{item.exchange.value}:{item.symbol}', 'tradingsymbol': item.symbol,
         'name': item.name, 'exchange': item.exchange.value, 'segment': item.segment,
         'instrument_type': item.instrument_type, 'token': item.token,
         'lot_size': item.lot_size, 'expiry': item.expiry.isoformat() if item.expiry else None,
         'strike': item.strike}
        for item in results[:100]
    ]}


# --- Broker Management ---
@app.post('/api/brokers/connect')
async def connect_broker(data: BrokerConnectIn):
    try:
        btype = BrokerType(data.broker_type)
    except ValueError:
        raise HTTPException(400, f"Unknown broker type: {data.broker_type}")
    
    broker = broker_factory.create_broker(btype, data.config)
    connected = await broker.connect()
    if connected:
        await broker.fetch_instruments()
        data_manager.attach_broker(broker)
        if hasattr(broker, 'start_websocket'):
            await broker.start_websocket()
    
    return {'connected': connected, 'broker': data.broker_type}

@app.get('/api/brokers/status')
async def broker_status():
    result = {}
    for btype, broker in broker_factory.get_all_brokers().items():
        result[btype.value] = {
            'connected': broker.is_connected,
            'ws_connected': getattr(broker, '_ws_connected', False),
            'name': broker.broker_name
        }
    return result

@app.post('/api/brokers/{broker_type}/disconnect')
async def disconnect_broker(broker_type: str):
    try:
        btype = BrokerType(broker_type)
    except ValueError:
        raise HTTPException(400, f"Unknown broker type: {broker_type}")
    
    broker = broker_factory.get_broker(btype)
    if broker:
        await broker.disconnect()
        broker_factory.remove_broker(btype)
    return {'disconnected': True}

@app.get('/api/brokers/instruments/search')
async def search_instruments(q: str, exchange: str = 'NSE'):
    results = []
    for broker in broker_factory.get_all_brokers().values():
        if broker.is_connected:
            insts = broker.search_instruments(q.upper())
            results.extend([{'symbol': i.symbol, 'name': i.name, 'token': i.token, 
                           'exchange': i.exchange.value, 'type': i.instrument_type} 
                          for i in insts])
    return {'results': results[:50]}


# --- Market Data ---
@app.get('/api/data/candles')
def get_candles(symbol: str = 'RELIANCE', timeframe: str = '5minute', limit: int = 300):
    with get_connection() as con:
        rows = con.execute(
            'SELECT * FROM candles WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?',
            (symbol, timeframe, min(limit, 2000))
        ).fetchall()
    return [dict(r) for r in reversed(rows)]

@app.get('/api/data/quote')
async def get_quote(symbols: str = 'RELIANCE'):
    sym_list = [s.strip() for s in symbols.split(',')]
    quotes = {}
    for broker in broker_factory.get_all_brokers().values():
        if broker.is_connected:
            q = await broker.get_quote(sym_list)
            quotes.update(q)
    return quotes

@app.get('/api/data/history')
async def get_history(symbol: str, timeframe: str = '5minute', days: int = 30):
    candles = await data_manager.fetch_and_store_history(symbol, timeframe, days)
    return {'symbol': symbol, 'timeframe': timeframe, 'candles_fetched': candles}

@app.websocket('/api/data/ws')
async def websocket_endpoint(websocket: WebSocket, symbol: str = 'RELIANCE'):
    await manager.connect(websocket)
    subscriptions = {symbol} if symbol and symbol != '_WATCHLIST_' else set()
    for subscribed_symbol in subscriptions:
        manager.subscribe(websocket, subscribed_symbol)
        data_manager.subscribe_symbol(subscribed_symbol)

    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)
            if msg.get('action') == 'subscribe':
                for subscribed_symbol in msg.get('symbols', []):
                    manager.subscribe(websocket, subscribed_symbol)
                    subscriptions.add(subscribed_symbol)
                    data_manager.subscribe_symbol(subscribed_symbol)
            elif msg.get('action') == 'unsubscribe':
                for subscribed_symbol in msg.get('symbols', []):
                    manager.unsubscribe(websocket, subscribed_symbol)
                    subscriptions.discard(subscribed_symbol)
                    if not manager.symbol_subscriptions.get(subscribed_symbol):
                        data_manager.unsubscribe_symbol(subscribed_symbol)
    except WebSocketDisconnect:
        manager.disconnect(websocket)
        for subscribed_symbol in subscriptions:
            if not manager.symbol_subscriptions.get(subscribed_symbol):
                data_manager.unsubscribe_symbol(subscribed_symbol)


# --- Technical Analysis ---
@app.get('/api/analysis/technical/indicators')
def get_technical_indicators(symbol: str = 'RELIANCE', timeframe: str = '5minute', limit: int = 200):
    with get_connection() as con:
        rows = con.execute(
            'SELECT * FROM candles WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?',
            (symbol, timeframe, limit)
        ).fetchall()
    
    if not rows:
        return {'error': 'No data'}
    
    df = dataframe_from_candles([dict(r) for r in reversed(rows)])
    indicators = compute_indicators(df)
    
    # Convert to serializable format
    result = {}
    for name, ind in indicators.items():
        result[name] = {
            'value': ind.value,
            'signal': ind.signal.value,
            'metadata': ind.metadata
        }
    return result

@app.get('/api/analysis/technical/multi-tf')
def get_multi_timeframe(symbol: str = 'RELIANCE'):
    timeframes = ['5minute', '15minute', '60minute', 'day']
    result = {}
    for tf in timeframes:
        with get_connection() as con:
            rows = con.execute(
                'SELECT * FROM candles WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT 100',
                (symbol, tf)
            ).fetchall()
        
        if rows:
            df = dataframe_from_candles([dict(r) for r in reversed(rows)])
            ind = compute_indicators(df)
            result[tf] = {name: {'value': i.value, 'signal': i.signal.value} for name, i in ind.items()}
    
    return {'symbol': symbol, 'timeframes': result}


# --- Fundamental Analysis ---
@app.get('/api/analysis/fundamental')
def get_fundamental(symbol: str = 'RELIANCE'):
    # In production, fetch from database or API
    # For now, return mock data structure
    return {
        'symbol': symbol,
        'ratios': {},
        'financials': {},
        'valuation': {},
        'score': {}
    }

@app.post('/api/analysis/fundamental/analyze')
def analyze_fundamental(data: dict):
    """Analyze fundamental data"""
    fundamentals = data.get('fundamentals', {})
    industry = data.get('industry', 'default')
    peers = data.get('peers', [])
    return analyze_fundamentals(fundamentals, industry, peers)


# --- Options Analysis ---
@app.post('/api/analysis/options/chain')
def options_chain_analysis(data: dict):
    """Analyze option chain"""
    chain = data.get('chain', [])
    spot = data.get('spot', 0)
    return analyze_option_chain(chain, spot)


# --- Market Breadth ---
@app.get('/api/analysis/breadth')
def get_market_breadth():
    # In production, fetch from database
    return {
        'breadth_score': 50,
        'market_regime': 'neutral',
        'signals': {}
    }


# --- Sentiment Analysis ---
@app.post('/api/analysis/sentiment')
def sentiment_analysis(data: dict):
    articles = data.get('articles', [])
    symbols = data.get('symbols', [])
    return analyze_news_sentiment(articles, symbols)


# --- Composite Scoring ---
@app.post('/api/analysis/composite')
def composite_score(data: dict):
    """Compute composite multi-factor score"""
    return compute_composite_score(
        symbol=data.get('symbol', 'RELIANCE'),
        timeframe=data.get('timeframe', 'swing'),
        technical=data.get('technical', {}),
        fundamental=data.get('fundamental', {}),
        options=data.get('options', {}),
        sentiment=data.get('sentiment', {}),
        macro=data.get('macro', {})
    )


# --- Strategies ---
@app.get('/api/strategies/templates')
def get_strategy_templates():
    return StrategyRegistry.get_templates()

@app.get('/api/strategies')
def list_strategies():
    with get_connection() as con:
        rows = con.execute('SELECT * FROM strategies ORDER BY id DESC').fetchall()
    return [{**dict(r), 'enabled': bool(r['enabled']), 'config': json_loads(r['config_json']),
             'symbols': json_loads(r['symbols_json']),
             'timeframes': json_loads(r['timeframes_json'])} for r in rows]

@app.post('/api/strategies')
def create_strategy(s: StrategyIn):
    with get_connection() as con:
        cur = con.execute(
            'INSERT INTO strategies(name, symbol, timeframe, enabled, config_json, symbols_json, timeframes_json, created_at, updated_at) '
            'VALUES(?,?,?,?,?,?,?,?,?)',
            (s.name, s.symbol, s.timeframe, int(s.enabled), json_dumps(s.config),
             json_dumps([s.symbol]), json_dumps([s.timeframe]), now_ts(), now_ts())
        )
        sid = cur.lastrowid
    return {'id': sid, 'message': 'Strategy created'}

@app.post('/api/strategies/{sid}/evaluate')
async def evaluate_strategy(sid: int, symbol: str = None, timeframe: str = None):
    with get_connection() as con:
        row = con.execute('SELECT * FROM strategies WHERE id=?', (sid,)).fetchone()
    
    if not row:
        raise HTTPException(404, 'Strategy not found')
    
    config = json_loads(row['config_json'])
    symbols = json_loads(row['symbols_json']) or [row['symbol']]
    timeframes = json_loads(row['timeframes_json']) or [row['timeframe']]
    
    if symbol:
        symbols = [symbol]
    if timeframe:
        timeframes = [timeframe]
    
    # Get strategy class
    strategy_class = StrategyRegistry._strategies.get(row['name'].replace(' ', '_'))
    if not strategy_class:
        # Try to find by type
        pass
    
    results = []
    for sym in symbols:
        for tf in timeframes:
            with get_connection() as con:
                rows = con.execute(
                    'SELECT * FROM candles WHERE symbol=? AND timeframe=? ORDER BY time',
                    (sym, tf)
                ).fetchall()
            
            if rows:
                candles = [dict(r) for r in rows]
                df = dataframe_from_candles(candles)
                indicators = compute_indicators(df)
                
                # Convert indicators dict to format expected by strategy
                ind_dict = {name: ind.value for name, ind in indicators.items()}
                
                # Run strategy (simplified)
                # In production, instantiate proper strategy class
                pass
    
    return {'results': results}


# --- Paper Trading ---
@app.get('/api/trading/account')
def get_account():
    return paper_engine.get_account_state().to_dict()

@app.get('/api/trading/positions')
def get_positions():
    prices = {s: q.ltp for s, q in data_manager._quote_cache.items()}
    result = []
    for symbol, position in paper_engine.positions.items():
        if not position.quantity:
            continue
        current_price = prices.get(symbol, position.current_price or position.avg_price)
        unrealized = position.quantity * (current_price - position.avg_price)
        result.append({
            'symbol': symbol,
            'quantity': position.quantity,
            'average_price': position.avg_price,
            'current_price': current_price,
            'market_value': position.quantity * current_price,
            'unrealized_pnl': unrealized,
            'unrealized_pnl_pct': ((current_price - position.avg_price) / position.avg_price * 100) if position.avg_price else 0,
        })
    return result

@app.get('/api/trading/performance')
def get_performance():
    return portfolio_tracker.get_performance_report()

@app.post('/api/trading/order')
def place_order(order: OrderIn):
    try:
        side = OrderSide(order.side)
        otype = OrderType(order.order_type)
    except ValueError:
        raise HTTPException(400, 'Invalid side or order_type')
    
    # Create a mock signal for the order
    signal = StrategySignal(
        action=SignalAction.BUY if side == OrderSide.BUY else SignalAction.SELL,
        symbol=order.symbol,
        timeframe='5minute',
        price=order.price or 0,
        confidence=1.0,
        reason=order.tag,
        stop_loss=order.stop_price,
        target=order.limit_price,
        quantity=order.quantity
    )
    
    try:
        paper_order = paper_engine.place_order(signal, order.quantity, otype, order.price,
                                               order.stop_price, order.limit_price, order.tag)
        return paper_order.to_dict()
    except ValueError as e:
        raise HTTPException(400, str(e))

@app.delete('/api/trading/order/{order_id}')
def cancel_order(order_id: str):
    success = paper_engine.cancel_order(order_id)
    return {'cancelled': success}

@app.post('/api/trading/risk/check')
def check_risk(signal: SignalIn):
    portfolio = paper_engine.get_account_state().to_dict()
    prices = {s: q.ltp for s, q in data_manager._quote_cache.items()}
    
    strat_signal = StrategySignal(
        action=SignalAction(signal.action),
        symbol=signal.symbol,
        timeframe=signal.timeframe,
        price=signal.price,
        confidence=signal.confidence,
        reason=signal.reason,
        stop_loss=signal.stop_loss,
        target=signal.target,
        quantity=signal.quantity
    )
    
    result = risk_manager.check_pre_trade(strat_signal, signal.quantity, portfolio, prices)
    return {
        'allowed': result.allowed,
        'action': result.action.value,
        'level': result.level.value,
        'reason': result.reason,
        'max_quantity': result.max_quantity,
        'suggested_quantity': result.suggested_quantity,
        'warnings': result.warnings
    }


# --- Existing Routes (Trendlines, Signals, etc.) ---
@app.get('/api/candles')
def get_candles_legacy(symbol: str = 'RELIANCE', timeframe: str = '5minute', limit: int = 300):
    with get_connection() as con:
        rows = con.execute(
            'SELECT * FROM candles WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?',
            (symbol, timeframe, min(limit, 2000))
        ).fetchall()
    return [dict(r) for r in reversed(rows)]

@app.post('/api/candles')
def add_candle(c: CandleIn):
    try:
        candle = validate_candle_ohlcv({
            "time": c.time, "open": c.open, "high": c.high, "low": c.low,
            "close": c.close, "volume": c.volume,
        })
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with get_connection() as con:
        con.execute('INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?)',
                    (c.symbol, c.timeframe, candle["time"], candle["open"], candle["high"],
                     candle["low"], candle["close"], candle["volume"]))
    return {'ok': True}

@app.post('/api/demo/advance')
def advance_demo():
    with get_connection() as con:
        last = con.execute('SELECT * FROM candles WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT 1',
                           ('RELIANCE', '5minute')).fetchone()
        try:
            previous = validate_candle_ohlcv(dict(last)) if last else None
        except (TypeError, ValueError, OverflowError) as exc:
            raise HTTPException(status_code=409, detail="Latest demo candle is invalid; refusing to advance demo history.") from exc
        if previous is None:
            raise HTTPException(status_code=409, detail="No demo candle is available to advance.")
        p = float(previous['close'])
        o = p
        c = max(1, p + random.uniform(-5, 5))
        row = ('RELIANCE', '5minute', int(last['time']) + 300, o, max(o, c) + random.random() * 2,
               min(o, c) - random.random() * 2, c, random.randint(4000, 22000))
        con.execute('INSERT INTO candles VALUES(?,?,?,?,?,?,?,?)', row)
    return {'ok': True, 'candle': dict(zip(['symbol', 'timeframe', 'time', 'open', 'high', 'low', 'close', 'volume'], row))}

@app.get('/api/trendlines')
def trendlines():
    with get_connection() as con:
        rows = con.execute('SELECT * FROM trendlines ORDER BY id DESC').fetchall()
    return [{**dict(r), 'enabled': bool(r['enabled'])} for r in rows]

@app.post('/api/trendlines')
def create_trendline(t: TrendlineIn):
    if t.t1 == t.t2:
        raise HTTPException(400, 'Trendline anchor timestamps must differ.')
    if t.crossing not in ('above', 'below') or t.action not in ('BUY', 'SELL'):
        raise HTTPException(400, 'Invalid crossing or action.')
    if t.trigger_mode not in ('candle_close', 'intrabar'):
        raise HTTPException(400, 'Invalid trigger mode.')
    with get_connection() as con:
        cur = con.execute('''INSERT INTO trendlines(name,symbol,timeframe,t1,p1,t2,p2,crossing,action,trigger_mode,buffer_pct,confirmation,enabled,created_at) 
                             VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                          (t.name, t.symbol, t.timeframe, t.t1, t.p1, t.t2, t.p2, t.crossing, t.action,
                           t.trigger_mode, t.buffer_pct, t.confirmation, int(t.enabled), now_ts()))
    return {'id': cur.lastrowid, 'message': 'Trendline saved'}

@app.get('/api/trendlines/suggest')
def suggest_trendlines(symbol: str = 'RELIANCE', timeframe: str = '5minute'):
    with get_connection() as con:
        candles = [dict(r) for r in con.execute('SELECT * FROM candles WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT 150', (symbol, timeframe)).fetchall()][::-1]
    if len(candles) < 7:
        return {'suggestions': [], 'note': 'Not enough candles to identify swing pivots.'}
    lows = []
    highs = []
    for i in range(2, len(candles) - 2):
        window = candles[i-2:i+3]
        if candles[i]['low'] == min(x['low'] for x in window):
            lows.append(candles[i])
        if candles[i]['high'] == max(x['high'] for x in window):
            highs.append(candles[i])
    out = []
    if len(lows) >= 2:
        a, b = lows[-2], lows[-1]
        out.append({'name': 'Suggested swing support', 'symbol': symbol, 'timeframe': timeframe,
                    't1': a['time'], 'p1': a['low'], 't2': b['time'], 'p2': b['low'],
                    'crossing': 'below', 'action': 'SELL', 'trigger_mode': 'candle_close',
                    'buffer_pct': 0.1, 'confirmation': 'volume', 'enabled': True,
                    'basis': 'Heuristic: line through two recent swing lows. Review before saving.'})
    if len(highs) >= 2:
        a, b = highs[-2], highs[-1]
        out.append({'name': 'Suggested swing resistance', 'symbol': symbol, 'timeframe': timeframe,
                    't1': a['time'], 'p1': a['high'], 't2': b['time'], 'p2': b['high'],
                    'crossing': 'above', 'action': 'BUY', 'trigger_mode': 'candle_close',
                    'buffer_pct': 0.1, 'confirmation': 'volume', 'enabled': True,
                    'basis': 'Heuristic: line through two recent swing highs. Review before saving.'})
    return {'suggestions': out, 'note': 'Algorithmic swing-pivot candidates, not AI predictions. Review anchors and direction before activation.'}

@app.patch('/api/trendlines/{tid}/toggle')
def toggle_trendline(tid: int):
    with get_connection() as con:
        row = con.execute('SELECT enabled FROM trendlines WHERE id=?', (tid,)).fetchone()
        if not row:
            raise HTTPException(404, 'Trendline not found')
        enabled = 0 if row['enabled'] else 1
        con.execute('UPDATE trendlines SET enabled=? WHERE id=?', (enabled, tid))
    return {'enabled': bool(enabled)}

@app.delete('/api/trendlines/{tid}')
def delete_trendline(tid: int):
    with get_connection() as con:
        con.execute('DELETE FROM trendlines WHERE id=?', (tid,))
    return {'ok': True}

@app.post('/api/trendlines/evaluate')
def evaluate_trendlines():
    with get_connection() as con:
        lines = con.execute("SELECT * FROM trendlines WHERE enabled=1 AND trigger_mode='candle_close'").fetchall()
        results = []
        for line in lines:
            candles = [dict(r) for r in con.execute('SELECT * FROM candles WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT 2', (line['symbol'], line['timeframe'])).fetchall()][::-1]
            if len(candles) < 2:
                continue
            prev, curr = candles[-2], candles[-1]
            if line['last_trigger_time'] == curr['time']:
                continue
            p_line = line_price(dict(line), int(prev['time']))
            c_line = line_price(dict(line), int(curr['time']))
            if crossed(float(prev['close']), float(curr['close']), p_line, c_line, line['crossing'], line['buffer_pct']):
                # Process signal
                candles_30 = [dict(r) for r in con.execute('SELECT * FROM candles WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT 30', (line['symbol'], line['timeframe'])).fetchall()][::-1]
                ai, ai_reason = ai_review(line['action'], candles_30, line['confirmation'])
                cash = float(con.execute("SELECT value FROM settings WHERE key='starting_cash'").fetchone()['value'])
                risk_ok, risk_reason = risk_check(float(curr['close']), 1, 1.0, cash, 1.0, 3.0, 0.0)
                status = 'REJECTED' if ai != 'PASS' or not risk_ok else 'VALIDATED'
                cur = con.execute('INSERT INTO signals(symbol,timeframe,action,source,trigger_price,status,reason,ai_decision,risk_ok,created_at,trendline_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                                  (line['symbol'], line['timeframe'], line['action'], 'trendline', float(curr['close']),
                                   status, f"Crossed {line['crossing']} trendline '{line['name']}' at {c_line:.2f}. {ai_reason} {risk_reason}",
                                   ai, int(risk_ok), now_ts(), line['id']))
                signal_id = cur.lastrowid
                if status == 'VALIDATED' and get_setting('auto_execute') == 'true' and get_setting('manual_pause') != 'true':
                    create_paper_order(con, signal_id, line['symbol'], line['action'], 1, float(curr['close']))
                    status = 'EXECUTED_PAPER'
                    con.execute('UPDATE signals SET status=? WHERE id=?', (status, signal_id))
                results.append({'signal_id': signal_id, 'status': status, 'ai_decision': ai, 'ai_reason': ai_reason, 'risk_ok': risk_ok, 'risk_reason': risk_reason})
                con.execute('UPDATE trendlines SET last_trigger_time=? WHERE id=?', (curr['time'], line['id']))
    return {'evaluated': len(lines), 'triggered': results}


# Helper functions from original main.py
def get_cash_and_pnl(con):
    cash = float(con.execute("SELECT value FROM settings WHERE key='starting_cash'").fetchone()['value'])
    return cash, 0.0

def create_paper_order(con, signal_id, symbol, action, qty, price):
    cur = con.execute("INSERT INTO orders(signal_id,symbol,side,quantity,order_type,price,status,mode,created_at) VALUES(?,?,?,?,? ,?,'FILLED','paper',?)",
                      (signal_id, symbol, action, qty, 'MARKET', price, now_ts()))
    pos = con.execute('SELECT * FROM positions WHERE symbol=?', (symbol,)).fetchone()
    signed = qty if action == 'BUY' else -qty
    if pos:
        newq = int(pos['quantity']) + signed
        if newq == 0:
            con.execute('DELETE FROM positions WHERE symbol=?', (symbol,))
        else:
            avg = price if (pos['quantity'] > 0 and signed > 0) or (pos['quantity'] < 0 and signed < 0) else float(pos['average_price'])
            con.execute('UPDATE positions SET quantity=?,average_price=?,updated_at=? WHERE symbol=?', (newq, avg, now_ts(), symbol))
    else:
        con.execute('INSERT INTO positions(symbol,quantity,average_price,updated_at) VALUES(?,?,?,?)', (symbol, signed, price, now_ts()))
    return cur.lastrowid

def process_signal(con, symbol, timeframe, action, price, source, reason, trendline_id=None, quantity=1, stop_pct=1, confirmation='none'):
    candles = [dict(r) for r in con.execute('SELECT * FROM candles WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT 30', (symbol, timeframe)).fetchall()][::-1]
    ai, ai_reason = ai_review(action, candles, confirmation)
    cash, daily_pnl = get_cash_and_pnl(con)
    risk_ok, risk_reason = risk_check(price, quantity, stop_pct, cash, float(get_setting('max_trade_risk_pct', 1.0)), float(get_setting('max_daily_loss_pct', 3.0)), daily_pnl)
    status = 'REJECTED' if ai != 'PASS' or not risk_ok else 'VALIDATED'
    cur = con.execute('INSERT INTO signals(symbol,timeframe,action,source,trigger_price,status,reason,ai_decision,risk_ok,created_at,trendline_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                      (symbol, timeframe, action, source, price, status, reason + ' ' + ai_reason + ' ' + risk_reason, ai, int(risk_ok), now_ts(), trendline_id))
    signal_id = cur.lastrowid
    if status == 'VALIDATED' and get_setting('auto_execute') == 'true' and get_setting('manual_pause') != 'true':
        create_paper_order(con, signal_id, symbol, action, quantity, price)
        status = 'EXECUTED_PAPER'
        con.execute('UPDATE signals SET status=? WHERE id=?', (status, signal_id))
    con.execute('INSERT INTO audit_logs(event,details,created_at) VALUES(?,?,?)', ('signal_evaluated', json_dumps({'signal_id': signal_id, 'status': status, 'ai': ai, 'risk': risk_ok}), now_ts()))
    return {'signal_id': signal_id, 'status': status, 'ai_decision': ai, 'ai_reason': ai_reason, 'risk_ok': risk_ok, 'risk_reason': risk_reason}

@app.get('/api/signals')
def signals():
    with get_connection() as con:
        rows = con.execute('SELECT * FROM signals ORDER BY id DESC LIMIT 100').fetchall()
    return [dict(r) for r in rows]

@app.get('/api/orders')
def orders():
    with get_connection() as con:
        rows = con.execute('SELECT * FROM orders ORDER BY id DESC LIMIT 100').fetchall()
    return [dict(r) for r in rows]

@app.get('/api/positions')
def positions_legacy():
    with get_connection() as con:
        rows = con.execute('SELECT * FROM positions ORDER BY symbol').fetchall()
    return [dict(r) for r in rows]

@app.get('/api/settings')
def settings_get():
    with get_connection() as con:
        rows = con.execute('SELECT * FROM settings').fetchall()
    return {r['key']: r['value'] for r in rows}

@app.patch('/api/settings')
def update_settings(s: SettingsIn):
    with get_connection() as con:
        for k, v in s.model_dump(exclude_none=True).items():
            con.execute('UPDATE settings SET value=? WHERE key=?', (str(v).lower() if isinstance(v, bool) else str(v), k))
        rows = con.execute('SELECT * FROM settings').fetchall()
    return {r['key']: r['value'] for r in rows}

@app.post('/api/emergency-stop')
def emergency_stop():
    with get_connection() as con:
        con.execute("UPDATE settings SET value='true' WHERE key='manual_pause'")
    return {'manual_pause': True, 'message': 'New paper entries paused.'}

@app.post('/api/resume')
def resume():
    with get_connection() as con:
        con.execute("UPDATE settings SET value='false' WHERE key='manual_pause'")
    return {'manual_pause': False}

@app.post('/api/strategy/evaluate')
def evaluate_strategy_legacy(symbol: str = 'RELIANCE', timeframe: str = '5minute', quantity: int = 1):
    with get_connection() as con:
        rows = con.execute('SELECT * FROM strategies WHERE symbol=? AND timeframe=? AND enabled=1', (symbol, timeframe)).fetchall()
        candles = [dict(r) for r in con.execute('SELECT * FROM candles WHERE symbol=? AND timeframe=? ORDER BY time', (symbol, timeframe)).fetchall()]
        out = []
        for s in rows:
            action, reason = strategy_signal(candles, json_loads(s['config_json']))
            if action:
                out.append(process_signal(con, symbol, timeframe, action, float(candles[-1]['close']), 'strategy', reason, quantity=quantity))
    return {'strategies_checked': len(rows), 'results': out}

@app.post('/api/signals/manual')
def manual_signal(e: EvaluateIn):
    with get_connection() as con:
        candles = [dict(r) for r in con.execute('SELECT * FROM candles WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT 30', (e.symbol, e.timeframe)).fetchall()][::-1]
        if not candles:
            raise HTTPException(404, 'No candles found')
        out = process_signal(con, e.symbol, e.timeframe, 'BUY', float(candles[-1]['close']), e.source, 'Manual test signal.', quantity=e.quantity, stop_pct=e.stop_pct)
    return out