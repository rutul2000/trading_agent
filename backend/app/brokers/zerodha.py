import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any
from urllib.parse import urlencode
import httpx
import websockets
from kiteconnect import KiteConnect, KiteTicker

from .base import (
    BrokerBase, BrokerType, Instrument, Quote, Candle, Order, Position, 
    Holding, Funds, OptionChainData, MarketDepth, Exchange, OrderSide, 
    OrderType, OrderStatus, ProductType
)
from ..config import settings

logger = logging.getLogger(__name__)


class ZerodhaBroker(BrokerBase):
    """Zerodha Kite Connect broker implementation"""
    
    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.api_key = config.get("api_key") or settings.zerodha_api_key
        self.api_secret = config.get("api_secret") or settings.zerodha_api_secret
        self.access_token = config.get("access_token") or settings.zerodha_access_token
        self.user_id = config.get("user_id") or settings.zerodha_user_id
        
        self.kite: Optional[KiteConnect] = None
        self.ticker: Optional[KiteTicker] = None
        self._instruments_cache: Dict[int, Instrument] = {}
        self._symbol_to_token: Dict[str, int] = {}
        self._subscribed_tokens: set = set()
        self._ws_reconnect_task: Optional[asyncio.Task] = None
    
    def get_broker_type(self) -> BrokerType:
        return BrokerType.ZERODHA
    
    @property
    def broker_name(self) -> str:
        return "Zerodha Kite Connect"
    
    # ==================== Connection Management ====================
    
    async def connect(self) -> bool:
        """Establish connection to Zerodha"""
        try:
            if not self.api_key or not self.api_secret:
                logger.error("Zerodha API key/secret not configured")
                return False
            
            self.kite = KiteConnect(api_key=self.api_key)
            
            if self.access_token:
                self.kite.set_access_token(self.access_token)
                # Validate session
                if await self.is_session_valid():
                    self.is_connected = True
                    logger.info("Zerodha session restored from access token")
                    return True
                else:
                    logger.warning("Stored access token invalid, need fresh login")
            
            # Generate login URL for manual login
            login_url = self.kite.login_url()
            logger.info(f"Zerodha login URL: {login_url}")
            logger.info("Please login and provide request_token to complete authentication")
            return False
            
        except Exception as e:
            logger.error(f"Zerodha connection error: {e}")
            return False
    
    async def complete_login(self, request_token: str) -> bool:
        """Complete login with request_token from redirect"""
        try:
            if not self.kite:
                return False
            
            data = self.kite.generate_session(request_token, api_secret=self.api_secret)
            self.access_token = data["access_token"]
            self.user_id = data["user_id"]
            self.kite.set_access_token(self.access_token)
            self.is_connected = True
            
            # Save to config
            self.config["access_token"] = self.access_token
            self.config["user_id"] = self.user_id
            
            logger.info(f"Zerodha login successful for user: {self.user_id}")
            return True
            
        except Exception as e:
            logger.error(f"Zerodha login completion error: {e}")
            return False
    
    async def disconnect(self) -> bool:
        """Disconnect from Zerodha"""
        try:
            await self.stop_websocket()
            if self.kite:
                self.kite = None
            self.is_connected = False
            self.access_token = None
            logger.info("Zerodha disconnected")
            return True
        except Exception as e:
            logger.error(f"Zerodha disconnect error: {e}")
            return False
    
    async def is_session_valid(self) -> bool:
        """Check if current session is valid"""
        try:
            if not self.kite or not self.access_token:
                return False
            profile = self.kite.profile()
            return profile is not None
        except Exception:
            return False
    
    async def refresh_session(self) -> bool:
        """Refresh session - requires manual login for Zerodha"""
        logger.warning("Zerodha requires manual login, cannot auto-refresh")
        return False
    
    # ==================== Instrument Master ====================
    
    async def fetch_instruments(self, exchange: Optional[Exchange] = None) -> List[Instrument]:
        """Download and cache instrument master"""
        try:
            if not self.kite:
                return []
            
            exchanges = [exchange.value] if exchange else ["NSE", "BSE", "NFO", "BFO", "CDS", "BCD", "MCX"]
            all_instruments = []
            
            for exch in exchanges:
                try:
                    instruments_data = self.kite.instruments(exch)
                    for item in instruments_data:
                        inst = self._parse_instrument(item)
                        if inst:
                            all_instruments.append(inst)
                            self._instruments_cache[inst.token] = inst
                            self._symbol_to_token[f"{exch}:{inst.symbol}"] = inst.token
                except Exception as e:
                    logger.warning(f"Failed to fetch instruments for {exch}: {e}")
            
            logger.info(f"Fetched {len(all_instruments)} instruments from Zerodha")
            return all_instruments
            
        except Exception as e:
            logger.error(f"Zerodha fetch_instruments error: {e}")
            return []
    
    def _parse_instrument(self, item: Dict) -> Optional[Instrument]:
        """Parse Zerodha instrument data"""
        try:
            # Skip expired/inactive
            if not item.get("tradingsymbol"):
                return None
            
            exchange_str = item.get("exchange", "NSE")
            exchange = Exchange(exchange_str) if exchange_str in Exchange._value2member_map_ else Exchange.NSE
            
            # Parse expiry
            expiry = None
            if item.get("expiry"):
                try:
                    expiry = datetime.strptime(str(item["expiry"]), "%Y-%m-%d")
                except ValueError:
                    pass
            
            return Instrument(
                token=int(item["instrument_token"]),
                symbol=item["tradingsymbol"],
                name=item.get("name", ""),
                exchange=exchange,
                segment=item.get("segment", ""),
                instrument_type=item.get("instrument_type", "EQ"),
                lot_size=int(item.get("lot_size", 1)),
                tick_size=float(item.get("tick_size", 0.05)),
                expiry=expiry,
                strike=float(item["strike"]) if item.get("strike") else None,
                is_active=True
            )
        except Exception as e:
            logger.debug(f"Failed to parse instrument: {e}")
            return None
    
    def search_instruments(self, query: str, exchange: Optional[Exchange] = None) -> List[Instrument]:
        """Search instruments locally"""
        query = query.upper()
        results = []
        
        for key, token in self._symbol_to_token.items():
            exch, symbol = key.split(":", 1)
            if exchange and exch != exchange.value:
                continue
            inst = self._instruments_cache.get(token)
            if inst and (query in symbol or query in (inst.name or "").upper()):
                results.append(inst)
        
        return results[:50]  # Limit results
    
    def get_instrument(self, symbol: str, exchange: Exchange = Exchange.NSE) -> Optional[Instrument]:
        """Get instrument by symbol"""
        key = f"{exchange.value}:{symbol.upper()}"
        token = self._symbol_to_token.get(key)
        if token:
            return self._instruments_cache.get(token)
        return None
    
    # ==================== Market Data (REST) ====================
    
    async def get_quote(self, symbols: List[str], exchange: Exchange = Exchange.NSE) -> Dict[str, Quote]:
        """Get LTP/OHLC quote for symbols"""
        try:
            if not self.kite:
                return {}
            
            # Format symbols for Kite: "NSE:RELIANCE"
            formatted = [f"{exchange.value}:{s}" for s in symbols]
            quotes_data = self.kite.quote(formatted)
            
            result = {}
            for key, data in quotes_data.items():
                symbol = key.split(":")[-1]
                result[symbol] = Quote(
                    symbol=symbol,
                    token=data["instrument_token"],
                    ltp=data["last_price"],
                    open=data["ohlc"]["open"],
                    high=data["ohlc"]["high"],
                    low=data["ohlc"]["low"],
                    close=data["ohlc"]["close"],
                    volume=data["volume"],
                    oi=data.get("oi"),
                    change=data.get("net_change", 0),
                    change_pct=data.get("net_change_pct", 0),
                    timestamp=datetime.now()
                )
            
            return result
            
        except Exception as e:
            logger.error(f"Zerodha get_quote error: {e}")
            return {}
    
    async def get_ohlc(self, symbols: List[str], exchange: Exchange = Exchange.NSE) -> Dict[str, Dict]:
        """Get OHLC data for symbols"""
        try:
            if not self.kite:
                return {}
            
            formatted = [f"{exchange.value}:{s}" for s in symbols]
            ohlc_data = self.kite.ohlc(formatted)
            
            result = {}
            for key, data in ohlc_data.items():
                symbol = key.split(":")[-1]
                result[symbol] = {
                    "open": data["ohlc"]["open"],
                    "high": data["ohlc"]["high"],
                    "low": data["ohlc"]["low"],
                    "close": data["ohlc"]["close"],
                    "last_price": data["last_price"],
                }
            
            return result
            
        except Exception as e:
            logger.error(f"Zerodha get_ohlc error: {e}")
            return {}
    
    async def get_historical_data(
        self, 
        symbol: str, 
        timeframe: str, 
        from_date: datetime, 
        to_date: datetime,
        exchange: Exchange = Exchange.NSE
    ) -> List[Candle]:
        """Get historical candles"""
        try:
            if not self.kite:
                return []
            
            instrument = self.get_instrument(symbol, exchange)
            if not instrument:
                logger.warning(f"Instrument not found: {symbol}")
                return []
            
            # Convert timeframe
            kite_interval = self._timeframe_to_kite(timeframe)
            
            data = self.kite.historical_data(
                instrument_token=instrument.token,
                from_date=from_date,
                to_date=to_date,
                interval=kite_interval,
                continuous=False,
                oi=False
            )
            
            candles = []
            for item in data:
                candles.append(Candle(
                    symbol=symbol,
                    timeframe=timeframe,
                    time=item["date"],
                    open=item["open"],
                    high=item["high"],
                    low=item["low"],
                    close=item["close"],
                    volume=item["volume"]
                ))
            
            return candles
            
        except Exception as e:
            logger.error(f"Zerodha get_historical_data error: {e}")
            return []
    
    def _timeframe_to_kite(self, timeframe: str) -> str:
        """Convert timeframe to Kite interval"""
        mapping = {
            "1minute": "minute",
            "3minute": "3minute",
            "5minute": "5minute",
            "10minute": "10minute",
            "15minute": "15minute",
            "30minute": "30minute",
            "60minute": "60minute",
            "day": "day",
        }
        return mapping.get(timeframe, "5minute")
    
    async def get_option_chain(
        self, 
        symbol: str, 
        expiry: datetime,
        exchange: Exchange = Exchange.NFO
    ) -> List[OptionChainData]:
        """Get option chain for symbol/expiry"""
        try:
            if not self.kite:
                return []
            
            # Find futures instrument for underlying
            underlying_inst = self.get_instrument(symbol, Exchange.NSE)
            if not underlying_inst:
                return []
            
            # Get all instruments for this expiry
            expiry_str = expiry.strftime("%Y-%m-%d")
            chain = []
            
            for token, inst in self._instruments_cache.items():
                if (inst.exchange == exchange and 
                    inst.expiry and 
                    inst.expiry.strftime("%Y-%m-%d") == expiry_str and
                    inst.symbol.startswith(symbol.upper())):
                    
                    # Get quote for this option
                    quote = self.kite.quote([f"{exchange.value}:{inst.symbol}"])
                    if quote:
                        qdata = quote.get(f"{exchange.value}:{inst.symbol}")
                        if qdata:
                            chain.append(OptionChainData(
                                symbol=inst.symbol,
                                expiry=inst.expiry,
                                strike=inst.strike or 0,
                                option_type=inst.instrument_type,
                                oi=qdata.get("oi", 0),
                                oi_change=qdata.get("oi_day_change", 0),
                                volume=qdata.get("volume", 0),
                                iv=qdata.get("implied_volatility", 0),
                                ltp=qdata.get("last_price", 0),
                                bid=qdata.get("depth", {}).get("buy", [{}])[0].get("price", 0),
                                ask=qdata.get("depth", {}).get("sell", [{}])[0].get("price", 0),
                                bid_qty=qdata.get("depth", {}).get("buy", [{}])[0].get("quantity", 0),
                                ask_qty=qdata.get("depth", {}).get("sell", [{}])[0].get("quantity", 0),
                                delta=qdata.get("greeks", {}).get("delta", 0),
                                gamma=qdata.get("greeks", {}).get("gamma", 0),
                                theta=qdata.get("greeks", {}).get("theta", 0),
                                vega=qdata.get("greeks", {}).get("vega", 0),
                                rho=qdata.get("greeks", {}).get("rho", 0),
                            ))
            
            return chain
            
        except Exception as e:
            logger.error(f"Zerodha get_option_chain error: {e}")
            return []
    
    async def get_market_depth(
        self, 
        symbol: str, 
        exchange: Exchange = Exchange.NSE
    ) -> MarketDepth:
        """Get market depth (order book)"""
        try:
            if not self.kite:
                return MarketDepth(symbol=symbol, token=0, bids=[], asks=[], timestamp=datetime.now())
            
            instrument = self.get_instrument(symbol, exchange)
            if not instrument:
                return MarketDepth(symbol=symbol, token=0, bids=[], asks=[], timestamp=datetime.now())
            
            quote = self.kite.quote([f"{exchange.value}:{symbol}"])
            qdata = quote.get(f"{exchange.value}:{symbol}")
            
            if not qdata or "depth" not in qdata:
                return MarketDepth(symbol=symbol, token=instrument.token, bids=[], asks=[], timestamp=datetime.now())
            
            depth = qdata["depth"]
            bids = depth.get("buy", [])[:5]
            asks = depth.get("sell", [])[:5]
            
            return MarketDepth(
                symbol=symbol,
                token=instrument.token,
                bids=[{"price": b["price"], "quantity": b["quantity"], "orders": b.get("orders", 0)} for b in bids],
                asks=[{"price": a["price"], "quantity": a["quantity"], "orders": a.get("orders", 0)} for a in asks],
                timestamp=datetime.now()
            )
            
        except Exception as e:
            logger.error(f"Zerodha get_market_depth error: {e}")
            return MarketDepth(symbol=symbol, token=0, bids=[], asks=[], timestamp=datetime.now())
    
    # ==================== WebSocket (Live Data) ====================
    
    async def start_websocket(self) -> bool:
        """Start WebSocket connection for live data"""
        try:
            if not self.kite or not self.access_token:
                return False
            
            if self.ticker and self._ws_connected:
                return True
            
            self.ticker = KiteTicker(self.api_key, self.access_token)
            
            # Set callbacks
            self.ticker.on_ticks = self._on_ticks
            self.ticker.on_connect = self._on_ws_connect
            self.ticker.on_close = self._on_ws_close
            self.ticker.on_error = self._on_ws_error
            self.ticker.on_reconnect = self._on_ws_reconnect
            self.ticker.on_noreconnect = self._on_ws_noreconnect
            
            # Start in background thread
            self._ws_task = asyncio.create_task(self._run_ticker())
            
            # Wait for connection
            for _ in range(50):  # 5 seconds
                if self._ws_connected:
                    logger.info("Zerodha WebSocket connected")
                    return True
                await asyncio.sleep(0.1)
            
            logger.warning("Zerodha WebSocket connection timeout")
            return False
            
        except Exception as e:
            logger.error(f"Zerodha start_websocket error: {e}")
            return False
    
    async def _run_ticker(self):
        """Run ticker in background"""
        try:
            if self.ticker:
                self.ticker.connect(threaded=True)
        except Exception as e:
            logger.error(f"Ticker thread error: {e}")
    
    def _on_ticks(self, ws, ticks):
        """Handle incoming ticks"""
        for tick in ticks:
            data = {
                "token": tick["instrument_token"],
                "symbol": self._token_to_symbol(tick["instrument_token"]),
                "ltp": tick["last_price"],
                "volume": tick["volume"],
                "oi": tick.get("oi"),
                "bid": tick["depth"]["buy"][0]["price"] if tick.get("depth", {}).get("buy") else 0,
                "ask": tick["depth"]["sell"][0]["price"] if tick.get("depth", {}).get("sell") else 0,
                "timestamp": tick.get("exchange_timestamp") or tick.get("last_trade_time") or datetime.now()
            }
            self._emit_tick(data)
    
    def _on_ws_connect(self, ws, response):
        self._ws_connected = True
        logger.info("Zerodha WS connected")
        # Resubscribe
        if self._subscribed_tokens:
            ws.subscribe(list(self._subscribed_tokens))
            ws.set_mode(ws.MODE_FULL, list(self._subscribed_tokens))
    
    def _on_ws_close(self, ws, code, reason):
        self._ws_connected = False
        logger.warning(f"Zerodha WS closed: {code} - {reason}")
    
    def _on_ws_error(self, ws, code, reason):
        logger.error(f"Zerodha WS error: {code} - {reason}")
    
    def _on_ws_reconnect(self, ws, attempts):
        logger.info(f"Zerodha WS reconnecting... attempt {attempts}")
    
    def _on_ws_noreconnect(self, ws):
        logger.error("Zerodha WS reconnection failed")
        self._ws_connected = False
    
    def _token_to_symbol(self, token: int) -> str:
        """Convert token to symbol"""
        inst = self._instruments_cache.get(token)
        return f"{inst.exchange.value}:{inst.symbol}" if inst else str(token)
    
    async def stop_websocket(self) -> bool:
        """Stop WebSocket connection"""
        try:
            if self.ticker:
                self.ticker.close()
                self.ticker = None
            self._ws_connected = False
            self._subscribed_tokens.clear()
            if self._ws_task:
                self._ws_task.cancel()
                self._ws_task = None
            logger.info("Zerodha WebSocket stopped")
            return True
        except Exception as e:
            logger.error(f"Zerodha stop_websocket error: {e}")
            return False
    
    async def subscribe(self, tokens: List[int], mode: str = "full") -> bool:
        """Subscribe to tokens"""
        try:
            if not self.ticker or not self._ws_connected:
                return False
            
            kite_mode = self.ticker.MODE_FULL
            if mode == "ltp":
                kite_mode = self.ticker.MODE_LTP
            elif mode == "quote":
                kite_mode = self.ticker.MODE_QUOTE
            
            self.ticker.subscribe(tokens)
            self.ticker.set_mode(kite_mode, tokens)
            self._subscribed_tokens.update(tokens)
            return True
        except Exception as e:
            logger.error(f"Zerodha subscribe error: {e}")
            return False
    
    async def unsubscribe(self, tokens: List[int]) -> bool:
        """Unsubscribe from tokens"""
        try:
            if not self.ticker or not self._ws_connected:
                return False
            
            self.ticker.unsubscribe(tokens)
            self._subscribed_tokens.difference_update(tokens)
            return True
        except Exception as e:
            logger.error(f"Zerodha unsubscribe error: {e}")
            return False
    
    # ==================== Order Management ====================
    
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
        try:
            if not self.kite:
                raise RuntimeError("Not connected to Zerodha")
            
            instrument = self.get_instrument(symbol, exchange)
            if not instrument:
                raise ValueError(f"Instrument not found: {symbol}")
            
            # Map enums to Kite values
            kite_side = self.kite.TRANSACTION_TYPE_BUY if side == OrderSide.BUY else self.kite.TRANSACTION_TYPE_SELL
            kite_order_type = self._map_order_type(order_type)
            kite_product = self._map_product(product)
            kite_exchange = self._map_exchange(exchange)
            
            order_id = self.kite.place_order(
                variety=variety,
                exchange=kite_exchange,
                tradingsymbol=symbol,
                transaction_type=kite_side,
                quantity=quantity,
                product=kite_product,
                order_type=kite_order_type,
                price=price,
                trigger_price=trigger_price,
                validity=validity,
                tag=tag
            )
            
            # Get order details
            order = await self.get_order_history(order_id)
            if order:
                return order[0]
            
            return Order(
                order_id=order_id,
                symbol=symbol,
                token=instrument.token,
                side=side,
                order_type=order_type,
                product=product,
                quantity=quantity,
                price=price,
                trigger_price=trigger_price,
                exchange=exchange,
                tag=tag
            )
            
        except Exception as e:
            logger.error(f"Zerodha place_order error: {e}")
            raise
    
    def _map_order_type(self, order_type: OrderType) -> str:
        mapping = {
            OrderType.MARKET: "MARKET",
            OrderType.LIMIT: "LIMIT",
            OrderType.SL: "SL",
            OrderType.SL_M: "SL-M",
        }
        return mapping.get(order_type, "MARKET")
    
    def _map_product(self, product: ProductType) -> str:
        mapping = {
            ProductType.CNC: "CNC",
            ProductType.MIS: "MIS",
            ProductType.NRML: "NRML",
            ProductType.CO: "CO",
            ProductType.BO: "BO",
        }
        return mapping.get(product, "MIS")
    
    def _map_exchange(self, exchange: Exchange) -> str:
        mapping = {
            Exchange.NSE: "NSE",
            Exchange.BSE: "BSE",
            Exchange.NFO: "NFO",
            Exchange.CDS: "CDS",
            Exchange.MCX: "MCX",
        }
        return mapping.get(exchange, "NSE")
    
    async def modify_order(
        self,
        order_id: str,
        quantity: Optional[int] = None,
        price: Optional[float] = None,
        trigger_price: Optional[float] = None,
        order_type: Optional[OrderType] = None
    ) -> Order:
        """Modify an order"""
        try:
            if not self.kite:
                raise RuntimeError("Not connected")
            
            params = {}
            if quantity is not None:
                params["quantity"] = quantity
            if price is not None:
                params["price"] = price
            if trigger_price is not None:
                params["trigger_price"] = trigger_price
            if order_type is not None:
                params["order_type"] = self._map_order_type(order_type)
            
            self.kite.modify_order(variety="regular", order_id=order_id, **params)
            
            orders = await self.get_order_history(order_id)
            if orders:
                return orders[0]
            raise ValueError("Order not found after modification")
            
        except Exception as e:
            logger.error(f"Zerodha modify_order error: {e}")
            raise
    
    async def cancel_order(self, order_id: str, variety: str = "regular") -> bool:
        """Cancel an order"""
        try:
            if not self.kite:
                raise RuntimeError("Not connected")
            
            self.kite.cancel_order(variety=variety, order_id=order_id)
            return True
        except Exception as e:
            logger.error(f"Zerodha cancel_order error: {e}")
            return False
    
    async def get_order_history(self, order_id: str) -> List[Order]:
        """Get order history"""
        try:
            if not self.kite:
                return []
            
            orders = self.kite.order_history(order_id)
            result = []
            for o in orders:
                result.append(self._parse_order(o))
            return result
        except Exception as e:
            logger.error(f"Zerodha get_order_history error: {e}")
            return []
    
    async def get_orders(self) -> List[Order]:
        """Get all orders for the day"""
        try:
            if not self.kite:
                return []
            
            orders = self.kite.orders()
            result = []
            for o in orders:
                result.append(self._parse_order(o))
            return result
        except Exception as e:
            logger.error(f"Zerodha get_orders error: {e}")
            return []
    
    def _parse_order(self, o: Dict) -> Order:
        """Parse Zerodha order to Order dataclass"""
        return Order(
            order_id=o["order_id"],
            symbol=o["tradingsymbol"],
            token=o["instrument_token"],
            side=OrderSide.BUY if o["transaction_type"] == "BUY" else OrderSide.SELL,
            order_type=OrderType(o["order_type"]),
            product=ProductType(o["product"]),
            quantity=o["quantity"],
            price=o["price"],
            trigger_price=o.get("trigger_price", 0),
            status=OrderStatus(o["status"]),
            filled_quantity=o["filled_quantity"],
            pending_quantity=o["pending_quantity"],
            average_price=o["average_price"],
            exchange=Exchange(o["exchange"]),
            tag=o.get("tag", ""),
            created_at=datetime.fromisoformat(o["order_timestamp"].replace("Z", "+00:00")) if "order_timestamp" in o else datetime.now(),
            updated_at=datetime.fromisoformat(o["exchange_timestamp"].replace("Z", "+00:00")) if "exchange_timestamp" in o else datetime.now()
        )
    
    async def get_trades(self, order_id: Optional[str] = None) -> List[Dict]:
        """Get trades/executions"""
        try:
            if not self.kite:
                return []
            
            if order_id:
                return self.kite.trades(order_id=order_id)
            return self.kite.trades()
        except Exception as e:
            logger.error(f"Zerodha get_trades error: {e}")
            return []
    
    # ==================== Portfolio ====================
    
    async def get_positions(self) -> List[Position]:
        """Get current positions"""
        try:
            if not self.kite:
                return []
            
            positions = self.kite.positions()
            result = []
            
            for p in positions.get("net", []):
                if p["quantity"] != 0:
                    result.append(Position(
                        symbol=p["tradingsymbol"],
                        token=p["instrument_token"],
                        exchange=Exchange(p["exchange"]),
                        product=ProductType(p["product"]),
                        quantity=p["quantity"],
                        average_price=p["average_price"],
                        ltp=p["last_price"],
                        pnl=p["pnl"],
                        unrealized_pnl=p["unrealised"],
                        realized_pnl=p["realised"],
                        multiplier=p.get("multiplier", 1)
                    ))
            
            return result
        except Exception as e:
            logger.error(f"Zerodha get_positions error: {e}")
            return []
    
    async def get_holdings(self) -> List[Holding]:
        """Get holdings (delivery)"""
        try:
            if not self.kite:
                return []
            
            holdings = self.kite.holdings()
            result = []
            
            for h in holdings:
                result.append(Holding(
                    symbol=h["tradingsymbol"],
                    token=h["instrument_token"],
                    exchange=Exchange(h["exchange"]),
                    quantity=h["quantity"],
                    average_price=h["average_price"],
                    ltp=h["last_price"],
                    pnl=h["pnl"],
                    day_change=h["day_change"],
                    day_change_pct=h["day_change_percentage"]
                ))
            
            return result
        except Exception as e:
            logger.error(f"Zerodha get_holdings error: {e}")
            return []
    
    async def get_funds(self) -> Funds:
        """Get funds/margins"""
        try:
            if not self.kite:
                return Funds(
                    equity={}, commodity={}, 
                    available_cash=0, used_margin=0, total_margin=0
                )
            
            margins = self.kite.margins()
            equity = margins.get("equity", {})
            commodity = margins.get("commodity", {})
            
            return Funds(
                equity={
                    "available_cash": equity.get("available", {}).get("cash", 0),
                    "used_margin": equity.get("utilised", {}).get("debits", 0),
                    "total_margin": equity.get("net", 0),
                },
                commodity={
                    "available_cash": commodity.get("available", {}).get("cash", 0),
                    "used_margin": commodity.get("utilised", {}).get("debits", 0),
                    "total_margin": commodity.get("net", 0),
                },
                available_cash=equity.get("available", {}).get("cash", 0),
                used_margin=equity.get("utilised", {}).get("debits", 0),
                total_margin=equity.get("net", 0)
            )
        except Exception as e:
            logger.error(f"Zerodha get_funds error: {e}")
            return Funds(
                equity={}, commodity={}, 
                available_cash=0, used_margin=0, total_margin=0
            )