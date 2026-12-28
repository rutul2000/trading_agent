"""
Background Task Scheduler
"""
import asyncio
import logging
from datetime import datetime, time, timedelta
from typing import Dict, List, Optional, Callable, Any
from dataclasses import dataclass
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from .config import settings
from .brokers.factory import broker_factory
from .data.manager import data_manager
from .execution.paper import paper_engine
from .execution.risk import risk_manager, RiskLevel
from .execution.portfolio import portfolio_tracker
from .db import get_connection, now_ts

logger = logging.getLogger(__name__)


class TradingScheduler:
    """Background scheduler for trading tasks"""
    
    def __init__(self):
        self.scheduler = AsyncIOScheduler()
        self.is_running = False
        self._tasks: Dict[str, asyncio.Task] = {}
        
        # Callbacks
        self.on_market_open: List[Callable] = []
        self.on_market_close: List[Callable] = []
        self.on_minute_bar: List[Callable] = []
        self.on_five_minute_bar: List[Callable] = []
        self.on_daily_bar: List[Callable] = []
    
    def start(self) -> None:
        """Start scheduler"""
        if self.is_running:
            return
        
        self.is_running = True
        
        # Market hours (IST)
        # Pre-market: 9:00-9:15
        # Market: 9:15-15:30
        # Post-market: 15:30-16:00
        
        # Schedule jobs
        self._schedule_market_jobs()
        self._schedule_data_jobs()
        self._schedule_risk_jobs()
        self._schedule_maintenance_jobs()
        
        self.scheduler.start()
        logger.info("Trading scheduler started")
    
    def stop(self) -> None:
        """Stop scheduler"""
        if not self.is_running:
            return
        
        self.scheduler.shutdown(wait=True)
        self.is_running = False
        
        # Cancel running tasks
        for task in self._tasks.values():
            task.cancel()
        
        logger.info("Trading scheduler stopped")
    
    def _schedule_market_jobs(self) -> None:
        """Schedule market hours jobs"""
        
        # Market open - 9:15 AM IST
        self.scheduler.add_job(
            self._market_open,
            CronTrigger(hour=9, minute=15, timezone='Asia/Kolkata'),
            id='market_open',
            name='Market Open'
        )
        
        # Market close - 3:30 PM IST
        self.scheduler.add_job(
            self._market_close,
            CronTrigger(hour=15, minute=30, timezone='Asia/Kolkata'),
            id='market_close',
            name='Market Close'
        )
        
        # Pre-market - 9:00 AM
        self.scheduler.add_job(
            self._pre_market,
            CronTrigger(hour=9, minute=0, timezone='Asia/Kolkata'),
            id='pre_market',
            name='Pre-Market'
        )
        
        # Post-market - 3:45 PM
        self.scheduler.add_job(
            self._post_market,
            CronTrigger(hour=15, minute=45, timezone='Asia/Kolkata'),
            id='post_market',
            name='Post-Market'
        )
    
    def _schedule_data_jobs(self) -> None:
        """Schedule data refresh jobs"""
        
        # Refresh live data every minute during market hours
        self.scheduler.add_job(
            self._refresh_live_data,
            CronTrigger(minute='*', hour='9-15', timezone='Asia/Kolkata'),
            id='refresh_live_data',
            name='Refresh Live Data'
        )
        
        # Refresh 5-minute bars
        self.scheduler.add_job(
            self._generate_5min_bars,
            CronTrigger(minute='*/5', hour='9-15', timezone='Asia/Kolkata'),
            id='generate_5min_bars',
            name='Generate 5-min Bars'
        )
        
        # Daily fundamental refresh - 6:00 AM
        self.scheduler.add_job(
            self._refresh_fundamental_data,
            CronTrigger(hour=6, minute=0, timezone='Asia/Kolkata'),
            id='refresh_fundamental',
            name='Refresh Fundamental Data'
        )
        
        # Daily macro refresh - 7:00 AM
        self.scheduler.add_job(
            self._refresh_macro_data,
            CronTrigger(hour=7, minute=0, timezone='Asia/Kolkata'),
            id='refresh_macro',
            name='Refresh Macro Data'
        )
    
    def _schedule_risk_jobs(self) -> None:
        """Schedule risk management jobs"""
        
        # Check stop losses every 30 seconds during market
        self.scheduler.add_job(
            self._check_stop_losses,
            CronTrigger(second='*/30', hour='9-15', timezone='Asia/Kolkata'),
            id='check_stop_losses',
            name='Check Stop Losses'
        )
        
        # Check take profits every minute
        self.scheduler.add_job(
            self._check_take_profits,
            CronTrigger(minute='*', hour='9-15', timezone='Asia/Kolkata'),
            id='check_take_profits',
            name='Check Take Profits'
        )
        
        # Portfolio risk check every 5 minutes
        self.scheduler.add_job(
            self._portfolio_risk_check,
            CronTrigger(minute='*/5', hour='9-15', timezone='Asia/Kolkata'),
            id='portfolio_risk_check',
            name='Portfolio Risk Check'
        )
        
        # Daily risk reset - 8:45 AM
        self.scheduler.add_job(
            self._daily_risk_reset,
            CronTrigger(hour=8, minute=45, timezone='Asia/Kolkata'),
            id='daily_risk_reset',
            name='Daily Risk Reset'
        )
    
    def _schedule_maintenance_jobs(self) -> None:
        """Schedule maintenance jobs"""
        
        # Database cleanup - 2:00 AM daily
        self.scheduler.add_job(
            self._database_cleanup,
            CronTrigger(hour=2, minute=0, timezone='Asia/Kolkata'),
            id='database_cleanup',
            name='Database Cleanup'
        )
        
        # Save state every 5 minutes
        self.scheduler.add_job(
            self._save_state,
            IntervalTrigger(minutes=5),
            id='save_state',
            name='Save State'
        )
        
        # Health check every minute
        self.scheduler.add_job(
            self._health_check,
            IntervalTrigger(minutes=1),
            id='health_check',
            name='Health Check'
        )
    
    # ==================== Job Handlers ====================
    
    async def _market_open(self) -> None:
        """Market open handler"""
        logger.info("Market opened")
        
        # Reset daily risk
        risk_manager.reset_daily(paper_engine.equity)
        
        # Connect brokers
        for broker in broker_factory.get_all_brokers().values():
            if not broker.is_connected:
                await broker.connect()
                if broker.is_connected:
                    await broker.start_websocket()
        
        # Start data manager
        await data_manager.start()
        
        # Subscribe to symbols
        # This would be dynamic based on active strategies/watchlist
        
        # Call callbacks
        for cb in self.on_market_open:
            try:
                await cb()
            except Exception as e:
                logger.error(f"Market open callback error: {e}")
    
    async def _market_close(self) -> None:
        """Market close handler"""
        logger.info("Market closed")
        
        # Final portfolio snapshot
        portfolio_tracker.snapshot()
        
        # Stop websockets
        for broker in broker_factory.get_all_brokers().values():
            if broker.is_connected:
                await broker.stop_websocket()
        
        # Call callbacks
        for cb in self.on_market_close:
            try:
                await cb()
            except Exception as e:
                logger.error(f"Market close callback error: {e}")
    
    async def _pre_market(self) -> None:
        """Pre-market preparation"""
        logger.info("Pre-market preparation")
        
        # Fetch overnight data
        # Update instrument master
        # Check corporate actions
        
        # Start brokers
        for broker in broker_factory.get_all_brokers().values():
            if not broker.is_connected:
                await broker.connect()
    
    async def _post_market(self) -> None:
        """Post-market processing"""
        logger.info("Post-market processing")
        
        # Generate daily candles
        # Calculate daily indicators
        # Update fundamental data
        # Run end-of-day risk report
        
        # Save state
        await self._save_state()
    
    async def _refresh_live_data(self) -> None:
        """Refresh live market data"""
        try:
            # This is handled by websocket callbacks
            # Just ensure connections are alive
            for broker in broker_factory.get_all_brokers().values():
                if broker.is_connected and not broker._ws_connected:
                    logger.warning(f"Broker {broker.broker_name} websocket disconnected, reconnecting...")
                    await broker.start_websocket()
        except Exception as e:
            logger.error(f"Live data refresh error: {e}")
    
    async def _generate_5min_bars(self) -> None:
        """Generate 5-minute bars from ticks"""
        # Handled by data_manager candle building
        pass
    
    async def _refresh_fundamental_data(self) -> None:
        """Refresh fundamental data"""
        logger.info("Refreshing fundamental data")
        # Would fetch from NSE/BSE APIs
        pass
    
    async def _refresh_macro_data(self) -> None:
        """Refresh macroeconomic data"""
        logger.info("Refreshing macro data")
        # Would fetch RBI, global indices, etc.
        pass
    
    async def _check_stop_losses(self) -> None:
        """Check and execute stop losses"""
        try:
            # Get current prices from quote cache
            prices = {}
            for symbol, quote in data_manager._quote_cache.items():
                prices[symbol] = quote.ltp
            
            if prices:
                executed = paper_engine.check_stop_losses(prices)
                if executed:
                    logger.info(f"Executed {len(executed)} stop loss orders")
        except Exception as e:
            logger.error(f"Stop loss check error: {e}")
    
    async def _check_take_profits(self) -> None:
        """Check and execute take profit orders"""
        try:
            prices = {}
            for symbol, quote in data_manager._quote_cache.items():
                prices[symbol] = quote.ltp
            
            if prices:
                executed = paper_engine.check_take_profits(prices)
                if executed:
                    logger.info(f"Executed {len(executed)} take profit orders")
        except Exception as e:
            logger.error(f"Take profit check error: {e}")
    
    async def _portfolio_risk_check(self) -> None:
        """Check portfolio risk"""
        try:
            portfolio = paper_engine.get_account_state()
            prices = {s: q.ltp for s, q in data_manager._quote_cache.items()}
            
            risk = risk_manager.check_portfolio_risk(portfolio.__dict__, prices)
            
            if risk.risk_level in [RiskLevel.HIGH, RiskLevel.CRITICAL]:
                logger.warning(f"Portfolio risk level: {risk.risk_level.value}")
                logger.warning(f"Leverage: {risk.leverage:.2f}, Drawdown: {risk.current_drawdown:.2f}%")
                
                # Check for liquidation
                should_liq, reason = risk_manager.should_liquidate(portfolio.__dict__, prices)
                if should_liq:
                    logger.critical(f"LIQUIDATION TRIGGERED: {reason}")
                    # Would trigger emergency liquidation
        except Exception as e:
            logger.error(f"Portfolio risk check error: {e}")
    
    async def _daily_risk_reset(self) -> None:
        """Daily risk reset"""
        logger.info("Daily risk reset")
        risk_manager.reset_daily(paper_engine.equity)
        paper_engine.reset_day()
    
    async def _database_cleanup(self) -> None:
        """Database cleanup"""
        logger.info("Database cleanup")
        try:
            with get_connection() as con:
                # Clean old ticks (keep last 7 days)
                cutoff = now_ts() - 7 * 86400
                con.execute('DELETE FROM ticks WHERE timestamp < ?', (cutoff,))
                
                # Clean old audit logs (keep last 90 days)
                cutoff = now_ts() - 90 * 86400
                con.execute('DELETE FROM audit_logs WHERE created_at < ?', (cutoff,))
                
                # Vacuum
                con.execute('VACUUM')
                
            logger.info("Database cleanup completed")
        except Exception as e:
            logger.error(f"Database cleanup error: {e}")
    
    async def _save_state(self) -> None:
        """Save trading state"""
        try:
            paper_engine._save_state()
            # Portfolio tracker state would be saved here
        except Exception as e:
            logger.error(f"Save state error: {e}")
    
    async def _health_check(self) -> None:
        """System health check"""
        try:
            # Check broker connections
            for broker in broker_factory.get_all_brokers().values():
                if broker.is_connected:
                    valid = await broker.is_session_valid()
                    if not valid:
                        logger.warning(f"Broker {broker.broker_name} session invalid")
            
            # Check data manager
            if not data_manager._running:
                logger.warning("Data manager not running")
            
            # Log key metrics
            portfolio = paper_engine.get_account_state()
            logger.debug(f"Health: Equity={portfolio.equity:.0f}, Positions={len(portfolio.positions)}, "
                        f"Daily PnL={portfolio.daily_pnl:.2f}")
        except Exception as e:
            logger.error(f"Health check error: {e}")
    
    # ==================== Manual Triggers ====================
    
    async def trigger_strategy_evaluation(self, symbols: List[str] = None) -> Dict:
        """Manually trigger strategy evaluation"""
        # This would evaluate all active strategies
        results = {}
        return results
    
    async def trigger_scan(self, scan_name: str) -> Dict:
        """Manually trigger market scan"""
        return {}
    
    def add_market_open_callback(self, cb: Callable) -> None:
        self.on_market_open.append(cb)
    
    def add_market_close_callback(self, cb: Callable) -> None:
        self.on_market_close.append(cb)


# Global scheduler instance
trading_scheduler = TradingScheduler()