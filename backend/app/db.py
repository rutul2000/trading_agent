import os
import sqlite3
from pathlib import Path
from contextlib import contextmanager
from typing import Generator, Optional, Any, Dict, List
from datetime import datetime
import json

from .config import settings


DB_PATH = settings.database_path


def get_db_path() -> str:
    return DB_PATH


@contextmanager
def get_connection() -> Generator[sqlite3.Connection, None, None]:
    """Context manager for database connections"""
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init_db() -> None:
    """Initialize all database tables"""
    with get_connection() as con:
        con.executescript('''
        -- Core trading tables
        CREATE TABLE IF NOT EXISTS candles (
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            time INTEGER NOT NULL,
            open REAL NOT NULL,
            high REAL NOT NULL,
            low REAL NOT NULL,
            close REAL NOT NULL,
            volume REAL NOT NULL,
            PRIMARY KEY(symbol, timeframe, time)
        );
        
        CREATE INDEX IF NOT EXISTS idx_candles_symbol_timeframe_time 
        ON candles(symbol, timeframe, time DESC);
        
        CREATE TABLE IF NOT EXISTS strategies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            type TEXT NOT NULL DEFAULT 'builtin',  -- 'builtin', 'custom'
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            config_json TEXT NOT NULL,
            symbols_json TEXT NOT NULL DEFAULT '[]',
            timeframes_json TEXT NOT NULL DEFAULT '[]',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        
        CREATE TABLE IF NOT EXISTS trendlines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            t1 INTEGER NOT NULL,
            p1 REAL NOT NULL,
            t2 INTEGER NOT NULL,
            p2 REAL NOT NULL,
            crossing TEXT NOT NULL,
            action TEXT NOT NULL,
            trigger_mode TEXT NOT NULL DEFAULT 'candle_close',
            buffer_pct REAL NOT NULL DEFAULT 0,
            confirmation TEXT NOT NULL DEFAULT 'none',
            enabled INTEGER NOT NULL DEFAULT 1,
            last_trigger_time INTEGER,
            created_at INTEGER NOT NULL
        );
        
        CREATE TABLE IF NOT EXISTS signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            action TEXT NOT NULL,
            source TEXT NOT NULL,
            trigger_price REAL NOT NULL,
            status TEXT NOT NULL,
            reason TEXT NOT NULL,
            ai_decision TEXT NOT NULL,
            risk_ok INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            trendline_id INTEGER,
            strategy_id INTEGER,
            FOREIGN KEY(trendline_id) REFERENCES trendlines(id),
            FOREIGN KEY(strategy_id) REFERENCES strategies(id)
        );
        
        CREATE INDEX IF NOT EXISTS idx_signals_symbol_created 
        ON signals(symbol, created_at DESC);
        
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            signal_id INTEGER,
            symbol TEXT NOT NULL,
            side TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            order_type TEXT NOT NULL,
            price REAL NOT NULL,
            status TEXT NOT NULL,
            mode TEXT NOT NULL DEFAULT 'paper',
            created_at INTEGER NOT NULL,
            FOREIGN KEY(signal_id) REFERENCES signals(id)
        );
        
        CREATE TABLE IF NOT EXISTS positions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL UNIQUE,
            quantity INTEGER NOT NULL,
            average_price REAL NOT NULL,
            updated_at INTEGER NOT NULL
        );
        
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        
        CREATE TABLE IF NOT EXISTS tick_states (
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            last_price REAL NOT NULL,
            tick_time INTEGER NOT NULL,
            PRIMARY KEY(symbol, timeframe)
        );
        
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event TEXT NOT NULL,
            details TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );
        
        -- Broker connections
        CREATE TABLE IF NOT EXISTS broker_connections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            broker_type TEXT NOT NULL,
            config_json TEXT NOT NULL,
            status TEXT DEFAULT 'disconnected',
            last_connected_at INTEGER,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        
        -- Instrument master
        CREATE TABLE IF NOT EXISTS instruments (
            token INTEGER PRIMARY KEY,
            symbol TEXT NOT NULL,
            name TEXT,
            exchange TEXT NOT NULL,
            segment TEXT NOT NULL,
            instrument_type TEXT,
            lot_size INTEGER,
            tick_size REAL,
            expiry DATE,
            strike REAL,
            is_active INTEGER DEFAULT 1,
            updated_at INTEGER NOT NULL
        );
        
        CREATE INDEX IF NOT EXISTS idx_instruments_symbol 
        ON instruments(symbol);
        CREATE INDEX IF NOT EXISTS idx_instruments_exchange_segment 
        ON instruments(exchange, segment);
        
        -- Live ticks (optional, for replay/analysis)
        CREATE TABLE IF NOT EXISTS ticks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            token INTEGER NOT NULL,
            price REAL NOT NULL,
            volume INTEGER,
            timestamp INTEGER NOT NULL,
            broker TEXT NOT NULL
        );
        
        CREATE INDEX IF NOT EXISTS idx_ticks_symbol_timestamp 
        ON ticks(symbol, timestamp DESC);
        
        -- Strategy evaluations
        CREATE TABLE IF NOT EXISTS strategy_evaluations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_id INTEGER,
            symbol TEXT,
            timeframe TEXT,
            action TEXT,
            indicators_json TEXT,
            score REAL,
            created_at INTEGER NOT NULL,
            FOREIGN KEY(strategy_id) REFERENCES strategies(id)
        );
        
        -- Fundamental data
        CREATE TABLE IF NOT EXISTS fundamentals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            date DATE NOT NULL,
            period TEXT NOT NULL,
            revenue REAL,
            ebitda REAL,
            pat REAL,
            eps REAL,
            pe_ratio REAL,
            pb_ratio REAL,
            peg_ratio REAL,
            ps_ratio REAL,
            ev_ebitda REAL,
            roe REAL,
            roce REAL,
            roa REAL,
            debt_equity REAL,
            current_ratio REAL,
            interest_coverage REAL,
            fcf_yield REAL,
            dividend_yield REAL,
            payout_ratio REAL,
            promoter_holding REAL,
            fii_holding REAL,
            dii_holding REAL,
            created_at INTEGER NOT NULL,
            UNIQUE(symbol, date, period)
        );
        
        CREATE INDEX IF NOT EXISTS idx_fundamentals_symbol_date 
        ON fundamentals(symbol, date DESC);
        
        -- Option chain snapshots
        CREATE TABLE IF NOT EXISTS option_chains (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            expiry DATE NOT NULL,
            strike REAL NOT NULL,
            option_type TEXT NOT NULL,
            oi INTEGER,
            oi_change INTEGER,
            volume INTEGER,
            iv REAL,
            ltp REAL,
            bid REAL,
            ask REAL,
            delta REAL,
            gamma REAL,
            theta REAL,
            vega REAL,
            rho REAL,
            timestamp INTEGER NOT NULL,
            UNIQUE(symbol, expiry, strike, option_type, timestamp)
        );
        
        CREATE INDEX IF NOT EXISTS idx_option_chains_symbol_expiry 
        ON option_chains(symbol, expiry, timestamp DESC);
        
        -- Option Greeks (aggregated)
        CREATE TABLE IF NOT EXISTS option_greeks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            expiry DATE NOT NULL,
            pcr REAL,
            max_pain REAL,
            pcr_oi REAL,
            pcr_vol REAL,
            total_ce_oi INTEGER,
            total_pe_oi INTEGER,
            total_ce_vol INTEGER,
            total_pe_vol INTEGER,
            iv_atm REAL,
            iv_rank REAL,
            iv_percentile REAL,
            timestamp INTEGER NOT NULL,
            UNIQUE(symbol, expiry, timestamp)
        );
        
        CREATE INDEX IF NOT EXISTS idx_option_greeks_symbol_expiry 
        ON option_greeks(symbol, expiry, timestamp DESC);
        
        -- Market breadth
        CREATE TABLE IF NOT EXISTS market_breadth (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date DATE NOT NULL UNIQUE,
            advances INTEGER,
            declines INTEGER,
            unchanged INTEGER,
            new_highs_52w INTEGER,
            new_lows_52w INTEGER,
            new_highs_20d INTEGER,
            new_lows_20d INTEGER,
            ad_line REAL,
            ad_ratio REAL,
            mcclellan_osc REAL,
            mcclellan_sum REAL,
            vix_close REAL,
            vix_change REAL,
            fii_net REAL,
            dii_net REAL,
            proprietary_net REAL,
            created_at INTEGER NOT NULL
        );
        
        -- Sector performance
        CREATE TABLE IF NOT EXISTS sector_performance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date DATE NOT NULL,
            sector TEXT NOT NULL,
            change_pct REAL,
            advance INTEGER,
            decline INTEGER,
            fii_net REAL,
            dii_net REAL,
            relative_strength REAL,
            momentum_score REAL,
            created_at INTEGER NOT NULL,
            UNIQUE(date, sector)
        );
        
        -- News & sentiment
        CREATE TABLE IF NOT EXISTS news_sentiment (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT,
            headline TEXT NOT NULL,
            summary TEXT,
            source TEXT,
            url TEXT,
            sentiment_score REAL,
            sentiment_label TEXT,
            entities_json TEXT,
            published_at INTEGER,
            fetched_at INTEGER NOT NULL
        );
        
        CREATE INDEX IF NOT EXISTS idx_news_symbol_published 
        ON news_sentiment(symbol, published_at DESC);
        
        -- Earnings calendar
        CREATE TABLE IF NOT EXISTS earnings_calendar (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            company_name TEXT,
            earnings_date DATE NOT NULL,
            period TEXT,
            estimate_eps REAL,
            actual_eps REAL,
            surprise_pct REAL,
            revenue_estimate REAL,
            revenue_actual REAL,
            status TEXT,
            created_at INTEGER NOT NULL,
            UNIQUE(symbol, earnings_date, period)
        );
        
        -- Macro indicators
        CREATE TABLE IF NOT EXISTS macro_indicators (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            indicator TEXT NOT NULL,
            value REAL NOT NULL,
            previous_value REAL,
            unit TEXT,
            frequency TEXT,
            date DATE NOT NULL,
            source TEXT,
            created_at INTEGER NOT NULL,
            UNIQUE(indicator, date)
        );
        
        -- Composite scores
        CREATE TABLE IF NOT EXISTS composite_scores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            date DATE NOT NULL,
            timeframe TEXT NOT NULL,
            technical_score REAL,
            fundamental_score REAL,
            options_score REAL,
            sentiment_score REAL,
            macro_score REAL,
            composite_score REAL,
            regime TEXT,
            rank INTEGER,
            factors_json TEXT,
            created_at INTEGER NOT NULL,
            UNIQUE(symbol, date, timeframe)
        );
        
        CREATE INDEX IF NOT EXISTS idx_composite_scores_date_score 
        ON composite_scores(date DESC, composite_score DESC);
        
        -- Backtest results
        CREATE TABLE IF NOT EXISTS backtest_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_id INTEGER,
            symbol TEXT,
            timeframe TEXT,
            start_date DATE,
            end_date DATE,
            total_trades INTEGER,
            win_rate REAL,
            profit_factor REAL,
            sharpe_ratio REAL,
            sortino_ratio REAL,
            max_drawdown REAL,
            total_return REAL,
            annualized_return REAL,
            avg_trade REAL,
            best_trade REAL,
            worst_trade REAL,
            equity_curve_json TEXT,
            params_json TEXT,
            created_at INTEGER NOT NULL,
            FOREIGN KEY(strategy_id) REFERENCES strategies(id)
        );
        
        -- Scanner results
        CREATE TABLE IF NOT EXISTS scanner_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scan_name TEXT,
            symbol TEXT,
            timeframe TEXT,
            signal TEXT,
            details_json TEXT,
            created_at INTEGER NOT NULL
        );
        
        CREATE INDEX IF NOT EXISTS idx_scanner_results_created 
        ON scanner_results(created_at DESC);
        ''')
        
        # Insert default settings
        now_ts = int(datetime.now().timestamp())
        defaults = {
            'paper_mode': 'true',
            'auto_execute': 'true',
            'manual_pause': 'false',
            'starting_cash': str(settings.default_starting_cash),
            'max_trade_risk_pct': str(settings.default_max_trade_risk_pct),
            'max_daily_loss_pct': str(settings.default_max_daily_loss_pct),
            'max_portfolio_risk_pct': str(settings.default_max_portfolio_risk_pct),
            'max_position_size_pct': str(settings.default_max_position_size_pct),
            'weight_technical': str(settings.weight_technical),
            'weight_fundamental': str(settings.weight_fundamental),
            'weight_options': str(settings.weight_options),
            'weight_sentiment': str(settings.weight_sentiment),
            'weight_macro': str(settings.weight_macro),
        }
        
        for k, v in defaults.items():
            con.execute(
                'INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)', 
                (k, v)
            )
        
        con.commit()


def get_setting(key: str, default: Any = None) -> Any:
    """Get a setting value"""
    with get_connection() as con:
        row = con.execute('SELECT value FROM settings WHERE key = ?', (key,)).fetchone()
        if row:
            val = row['value']
            if val.lower() in ('true', 'false'):
                return val.lower() == 'true'
            try:
                return float(val)
            except ValueError:
                return val
        return default


def set_setting(key: str, value: Any) -> None:
    """Set a setting value"""
    with get_connection() as con:
        con.execute(
            'INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)',
            (key, str(value).lower() if isinstance(value, bool) else str(value))
        )
        con.commit()


def now_ts() -> int:
    return int(datetime.now().timestamp())


def row_to_dict(row: sqlite3.Row) -> Dict:
    """Convert sqlite3.Row to dict"""
    return dict(row) if row else {}


def rows_to_list(rows: List[sqlite3.Row]) -> List[Dict]:
    """Convert list of rows to list of dicts"""
    return [dict(row) for row in rows]


# JSON helpers for complex fields
def json_dumps(obj: Any) -> str:
    return json.dumps(obj, default=str)


def json_loads(s: str) -> Any:
    try:
        return json.loads(s)
    except (json.JSONDecodeError, TypeError):
        return None