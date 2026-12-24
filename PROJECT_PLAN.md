# Trading Agent - Full Application Plan

## Architecture Overview (Monorepo)
```
trading-agent/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app + routes
│   │   ├── db.py                # Database (SQLite)
│   │   ├── logic.py             # Core logic (indicators, signals, risk)
│   │   ├── config.py            # Configuration management
│   │   ├── scheduler.py         # Background tasks
│   │   ├── brokers/
│   │   │   ├── __init__.py
│   │   │   ├── base.py          # Abstract broker interface
│   │   │   ├── zerodha.py       # Zerodha Kite Connect
│   │   │   ├── upstox.py        # Upstox API
│   │   │   ├── angelone.py      # Angel One SmartAPI
│   │   │   ├── fyers.py         # Fyers API
│   │   │   └── factory.py       # Broker factory
│   │   ├── data/
│   │   │   ├── __init__.py
│   │   │   ├── manager.py       # Data manager (REST + WebSocket)
│   │   │   ├── websocket.py     # Unified WebSocket handler
│   │   │   ├── instruments.py   # Instrument master management
│   │   │   └── fundamental.py   # Fundamental data fetcher
│   │   ├── analysis/
│   │   │   ├── __init__.py
│   │   │   ├── technical/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── indicators.py    # Technical indicators (pandas-ta + TA-Lib)
│   │   │   │   ├── patterns.py      # Candlestick/chart patterns
│   │   │   │   ├── multi_tf.py      # Multi-timeframe analysis
│   │   │   │   └── volume_profile.py # VWAP, volume profile, footprint
│   │   │   ├── fundamental/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── ratios.py        # PE, PB, ROE, ROCE, debt ratios
│   │   │   │   ├── financials.py    # Quarterly/annual results
│   │   │   │   ├── valuation.py     # DCF, relative valuation
│   │   │   │   └── screener.py      # Fundamental screener
│   │   │   ├── options/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── greeks.py        # Delta, Gamma, Theta, Vega, Rho
│   │   │   │   ├── oi_analysis.py   # Open interest, PCR, max pain
│   │   │   │   ├── iv_surface.py    # IV skew, term structure
│   │   │   │   ├── option_chain.py  # Option chain parser
│   │   │   │   └── strategies.py    # Option strategies (straddle, strangle, etc.)
│   │   │   ├── market_breadth/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── advance_decline.py
│   │   │   │   ├── sector_rotation.py
│   │   │   │   ├── fii_dii_flows.py
│   │   │   │   ├── vix_analysis.py
│   │   │   │   └── new_highs_lows.py
│   │   │   ├── sentiment/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── news.py          # News API integration
│   │   │   │   ├── social.py        # Social media sentiment
│   │   │   │   ├── earnings.py      # Earnings calendar
│   │   │   │   └── corporate_actions.py
│   │   │   ├── macro/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── economic.py      # RBI, inflation, GDP, USDINR
│   │   │   │   ├── global_indices.py
│   │   │   │   └── correlations.py
│   │   │   ├── composite/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── scorer.py        # Multi-factor scoring engine
│   │   │   │   ├── regime.py        # Market regime detection
│   │   │   │   └── ml_models.py     # ML predictions (optional)
│   │   │   └── scanner/
│   │   │       ├── __init__.py
│   │   │       ├── market_scanner.py
│   │   │       └── alert_engine.py
│   │   ├── strategies/
│   │   │   ├── __init__.py
│   │   │   ├── base.py          # Base strategy class
│   │   │   ├── registry.py      # Strategy registry
│   │   │   ├── technical/
│   │   │   │   ├── ema_rsi_vol.py
│   │   │   │   ├── macd_cross.py
│   │   │   │   ├── bollinger_mean_rev.py
│   │   │   │   ├── supertrend.py
│   │   │   │   ├── vwap_reclaim.py
│   │   │   │   └── volume_breakout.py
│   │   │   ├── fundamental/
│   │   │   │   ├── value_investing.py
│   │   │   │   ├── growth_momentum.py
│   │   │   │   └── quality_factor.py
│   │   │   ├── options/
│   │   │   │   ├── theta_decay.py
│   │   │   │   ├── iv_rank.py
│   │   │   │   └── gamma_scalping.py
│   │   │   ├── multi_factor/
│   │   │   │   ├── tech_fundamental.py
│   │   │   │   ├── tech_options.py
│   │   │   │   └── composite_alpha.py
│   │   │   └── custom.py        # Custom strategy builder
│   │   ├── execution/
│   │   │   ├── __init__.py
│   │   │   ├── paper.py         # Paper trading engine
│   │   │   ├── risk.py          # Risk management
│   │   │   └── portfolio.py     # Portfolio tracking
│   │   └── backtest/
│   │       ├── __init__.py
│   │       ├── engine.py        # Backtesting engine
│   │       ├── metrics.py       # Performance metrics
│   │       └── optimizer.py     # Parameter optimization
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── app/
│   │   ├── page.tsx             # Main dashboard
│   │   ├── layout.tsx
│   │   ├── globals.css
│   │   ├── api/                 # API route handlers
│   │   ├── components/
│   │   │   ├── TradingChart.tsx
│   │   │   ├── LiveChart.tsx    # Real-time chart
│   │   │   ├── StrategyBuilder.tsx
│   │   │   ├── ScannerPanel.tsx
│   │   │   ├── PortfolioPanel.tsx
│   │   │   ├── BrokerConfig.tsx
│   │   │   ├── SignalLog.tsx
│   │   │   ├── FundamentalPanel.tsx
│   │   │   ├── OptionsPanel.tsx
│   │   │   ├── MarketBreadthPanel.tsx
│   │   │   ├── SentimentPanel.tsx
│   │   │   ├── CompositeScore.tsx
│   │   │   └── BacktestPanel.tsx
│   │   └── hooks/
│   │       ├── useWebSocket.ts
│   │       ├── useStrategies.ts
│   │       ├── useBroker.ts
│   │       └── useAnalysis.ts
│   ├── package.json
│   └── tsconfig.json
└── docker-compose.yml
```

## Analysis Modules Detail

### 1. Technical Analysis (Enhanced)
- **Indicators**: 50+ (EMA, SMA, RSI, MACD, BB, ATR, ADX, SuperTrend, Ichimoku, VWAP, OBV, MFI, CMF, PSAR, etc.)
- **Patterns**: 30+ candlestick + chart patterns (Head & Shoulders, Double Top/Bottom, Flags, Triangles, Wedges)
- **Multi-Timeframe**: Confluence analysis across 1m, 5m, 15m, 1h, 4h, 1d, 1w
- **Volume Profile**: VWAP, POC, VAH/VAL, TPO, Footprint, CVD

### 2. Fundamental Analysis
- **Ratios**: PE, PB, PEG, PS, EV/EBITDA, ROE, ROCE, ROA, Debt/Equity, Current Ratio, Interest Coverage
- **Financials**: Revenue, EBITDA, PAT, EPS growth (YoY, QoQ), margins, cash flow
- **Valuation**: DCF model, Relative valuation (peer comparison), Graham number, Fair value
- **Quality**: Piotroski F-Score, Altman Z-Score, Beneish M-Score
- **Screener**: Custom filters on 100+ fundamental metrics

### 3. Options Flow & Greeks
- **Greeks**: Real-time Delta, Gamma, Theta, Vega, Rho calculation
- **OI Analysis**: PCR (Put-Call Ratio), OI change, OI buildup/long buildup/short covering
- **Max Pain**: Option pain calculation, strike-wise OI
- **IV Surface**: IV skew (smile/smirk), IV term structure, IV Rank/Percentile
- **Option Chain**: Full chain parsing, Greeks per strike, PCR per strike
- **Strategies**: Straddle, Strangle, Iron Condor, Butterfly, Calendar spreads with P&L

### 4. Market Breadth & Internals
- **Advance/Decline**: A/D line, A/D ratio, McClellan Oscillator/Summation
- **New Highs/Lows**: 52-week, 20-day, percentage of stocks
- **Sector Rotation**: Relative strength vs Nifty, sector momentum, ETF flows
- **FII/DII Flows**: Daily net flows, cumulative, impact on sectors
- **VIX Analysis**: VIX term structure, VIX/Nifty correlation, fear/greed index
- **Correlation Matrix**: Inter-market (Nifty, Bank Nifty, USDINR, Crude, Gold, Bonds)

### 5. News & Sentiment
- **News Sources**: Moneycontrol, ET, Business Standard, Reuters, Bloomberg (API/RSS)
- **Sentiment Scoring**: NLP on headlines, entity extraction (stock-specific)
- **Earnings Calendar**: Upcoming earnings, estimates vs actual, surprise history
- **Corporate Actions**: Dividends, splits, bonuses, buybacks, board meetings
- **Analyst Actions**: Rating changes, target price revisions

### 6. Macro & Economic
- **RBI Policy**: Repo rate, CRR, SLR, policy stance, minutes
- **Economic Data**: CPI, WPI, IIP, GDP, PMI, Trade deficit
- **Currency**: USDINR, DXY, EM currency basket
- **Commodities**: Crude (Brent/WTI), Gold, Copper, Steel
- **Global Indices**: SPX, NDX, DAX, FTSE, Nikkei, Hang Seng
- **Bond Yields**: 10Y GOI, US 10Y, yield curve, spread analysis

### 7. Composite Scoring Engine
- **Multi-Factor Model**: Weighted combination of Technical (40%), Fundamental (25%), Options (20%), Sentiment (10%), Macro (5%)
- **Regime Detection**: Bull/Bear/Sideways/High-Vol regime using HMM or rule-based
- **Factor Timing**: Which factors work in current regime
- **Ranking**: Universe ranking by composite score
- **Explainability**: SHAP values, factor contribution breakdown

## Database Schema Additions

```sql
-- Fundamental data
CREATE TABLE fundamentals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL,
  date DATE NOT NULL,
  period TEXT NOT NULL,  -- 'quarterly', 'annual', 'ttm'
  revenue REAL, ebitda REAL, pat REAL, eps REAL,
  pe_ratio REAL, pb_ratio REAL, peg_ratio REAL, ps_ratio REAL, ev_ebitda REAL,
  roe REAL, roce REAL, roa REAL, debt_equity REAL, current_ratio REAL,
  interest_coverage REAL, fcf_yield REAL, dividend_yield REAL,
  payout_ratio REAL, promoter_holding REAL, fii_holding REAL, dii_holding REAL,
  created_at INTEGER, UNIQUE(symbol, date, period)
);

-- Option chain snapshots
CREATE TABLE option_chains (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL,
  expiry DATE NOT NULL,
  strike REAL NOT NULL,
  option_type TEXT NOT NULL,  -- 'CE', 'PE'
  oi INTEGER, oi_change INTEGER, volume INTEGER,
  iv REAL, ltp REAL, bid REAL, ask REAL,
  delta REAL, gamma REAL, theta REAL, vega REAL, rho REAL,
  timestamp INTEGER NOT NULL,
  UNIQUE(symbol, expiry, strike, option_type, timestamp)
);

-- Option Greeks (aggregated)
CREATE TABLE option_greeks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL,
  expiry DATE NOT NULL,
  pcr REAL, max_pain REAL, pcr_oi REAL, pcr_vol REAL,
  total_ce_oi INTEGER, total_pe_oi INTEGER,
  total_ce_vol INTEGER, total_pe_vol INTEGER,
  iv_atm REAL, iv_rank REAL, iv_percentile REAL,
  timestamp INTEGER NOT NULL,
  UNIQUE(symbol, expiry, timestamp)
);

-- Market breadth
CREATE TABLE market_breadth (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date DATE NOT NULL UNIQUE,
  advances INTEGER, declines INTEGER, unchanged INTEGER,
  new_highs_52w INTEGER, new_lows_52w INTEGER,
  new_highs_20d INTEGER, new_lows_20d INTEGER,
  ad_line REAL, ad_ratio REAL, mcclellan_osc REAL, mcclellan_sum REAL,
  vix_close REAL, vix_change REAL,
  fii_net REAL, dii_net REAL, proprietary_net REAL,
  created_at INTEGER
);

-- Sector performance
CREATE TABLE sector_performance (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date DATE NOT NULL,
  sector TEXT NOT NULL,
  change_pct REAL, advance INTEGER, decline INTEGER,
  fii_net REAL, dii_net REAL,
  relative_strength REAL, momentum_score REAL,
  created_at INTEGER,
  UNIQUE(date, sector)
);

-- News & sentiment
CREATE TABLE news_sentiment (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT,
  headline TEXT NOT NULL,
  summary TEXT,
  source TEXT, url TEXT,
  sentiment_score REAL,  -- -1 to 1
  sentiment_label TEXT,  -- 'positive', 'negative', 'neutral'
  entities_json TEXT,    -- extracted stock names
  published_at INTEGER,
  fetched_at INTEGER
);

-- Earnings calendar
CREATE TABLE earnings_calendar (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL,
  company_name TEXT,
  earnings_date DATE NOT NULL,
  period TEXT,  -- 'Q1', 'Q2', 'Q3', 'Q4', 'FY'
  estimate_eps REAL, actual_eps REAL, surprise_pct REAL,
  revenue_estimate REAL, revenue_actual REAL,
  status TEXT,  -- 'upcoming', 'released', 'postponed'
  created_at INTEGER,
  UNIQUE(symbol, earnings_date, period)
);

-- Macro indicators
CREATE TABLE macro_indicators (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  indicator TEXT NOT NULL,  -- 'repo_rate', 'cpi', 'gdp', 'usdinr', 'crude', 'gold', 'us10y', 'india10y'
  value REAL NOT NULL,
  previous_value REAL,
  unit TEXT,  -- '%', 'bps', 'INR', 'USD', 'index'
  frequency TEXT,  -- 'daily', 'weekly', 'monthly', 'quarterly'
  date DATE NOT NULL,
  source TEXT,
  created_at INTEGER,
  UNIQUE(indicator, date)
);

-- Composite scores
CREATE TABLE composite_scores (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL,
  date DATE NOT NULL,
  timeframe TEXT NOT NULL,  -- 'intraday', 'swing', 'positional', 'longterm'
  technical_score REAL, fundamental_score REAL, options_score REAL,
  sentiment_score REAL, macro_score REAL,
  composite_score REAL,
  regime TEXT,  -- 'bull', 'bear', 'sideways', 'high_vol'
  rank INTEGER,  -- universe rank
  factors_json TEXT,  -- detailed breakdown
  created_at INTEGER,
  UNIQUE(symbol, date, timeframe)
);

-- Strategy backtest results
CREATE TABLE backtest_results (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  strategy_id INTEGER,
  symbol TEXT,
  timeframe TEXT,
  start_date DATE, end_date DATE,
  total_trades INTEGER, win_rate REAL, profit_factor REAL,
  sharpe_ratio REAL, sortino_ratio REAL, max_drawdown REAL,
  total_return REAL, annualized_return REAL,
  avg_trade REAL, best_trade REAL, worst_trade REAL,
  equity_curve_json TEXT,
  params_json TEXT,
  created_at INTEGER,
  FOREIGN KEY(strategy_id) REFERENCES strategies(id)
);
```

## API Endpoints (Extended)

### Analysis Endpoints
- `GET /api/analysis/technical/indicators` - Compute 50+ indicators
- `GET /api/analysis/technical/patterns` - Detect patterns
- `GET /api/analysis/technical/multi-tf` - Multi-timeframe confluence
- `GET /api/analysis/technical/volume-profile` - VWAP, POC, VAH/VAL
- `GET /api/analysis/fundamental/ratios` - Key ratios
- `GET /api/analysis/fundamental/financials` - Quarterly/annual data
- `GET /api/analysis/fundamental/valuation` - DCF, fair value
- `GET /api/analysis/fundamental/screener` - Fundamental screener
- `GET /api/analysis/options/chain` - Full option chain with Greeks
- `GET /api/analysis/options/greeks` - Aggregated Greeks
- `GET /api/analysis/options/iv-surface` - IV skew, term structure
- `GET /api/analysis/options/max-pain` - Max pain calculation
- `GET /api/analysis/breadth/overview` - Market breadth summary
- `GET /api/analysis/breadth/sector` - Sector rotation
- `GET /api/analysis/breadth/fii-dii` - FII/DII flows
- `GET /api/analysis/sentiment/news` - News with sentiment
- `GET /api/analysis/sentiment/earnings` - Earnings calendar
- `GET /api/analysis/macro/indicators` - Economic indicators
- `GET /api/analysis/composite/score` - Multi-factor composite score
- `GET /api/analysis/composite/ranking` - Universe ranking
- `POST /api/analysis/scan` - Run custom scanner

### Strategy Endpoints
- `GET /api/strategies/templates` - Built-in strategy templates
- `POST /api/strategies/custom` - Create custom strategy
- `POST /api/strategies/{id}/evaluate` - Real-time evaluation
- `POST /api/strategies/{id}/backtest` - Run backtest
- `POST /api/strategies/{id}/optimize` - Parameter optimization
- `GET /api/strategies/{id}/performance` - Live performance

### Paper Trading
- `GET /api/trading/portfolio` - Positions, P&L, allocation
- `GET /api/trading/history` - Trade history
- `POST /api/trading/order` - Place order (paper)
- `POST /api/trading/risk/check` - Pre-trade risk check
- `GET /api/trading/analytics` - Performance analytics

## Environment Variables (.env)
```env
# App
APP_ENV=development
DEBUG=true
SECRET_KEY=your-secret-key

# Database
DATABASE_URL=sqlite:///./trading_agent.db

# Brokers
ZERODHA_API_KEY=
ZERODHA_API_SECRET=
ZERODHA_ACCESS_TOKEN=
ZERODHA_USER_ID=

UPSTOX_API_KEY=
UPSTOX_API_SECRET=
UPSTOX_ACCESS_TOKEN=

ANGELONE_API_KEY=
ANGELONE_CLIENT_ID=
ANGELONE_PIN=
ANGELONE_TOTP_SECRET=

FYERS_APP_ID=
FYERS_SECRET_KEY=
FYERS_ACCESS_TOKEN=

# Data APIs
NSE_API_KEY=  # For fundamental data
ALPHA_VANTAGE_API_KEY=  # Global macro
NEWSAPI_KEY=  # News sentiment
TWITTER_BEARER_TOKEN=  # Social sentiment

# Risk Settings
DEFAULT_MAX_TRADE_RISK_PCT=1.0
DEFAULT_MAX_DAILY_LOSS_PCT=3.0
DEFAULT_MAX_PORTFOLIO_RISK_PCT=10.0
DEFAULT_STARTING_CASH=100000
DEFAULT_MAX_POSITION_SIZE_PCT=10.0

# Analysis Weights (Composite Scorer)
WEIGHT_TECHNICAL=0.40
WEIGHT_FUNDAMENTAL=0.25
WEIGHT_OPTIONS=0.20
WEIGHT_SENTIMENT=0.10
WEIGHT_MACRO=0.05

# Scheduler
SCAN_INTERVAL_MINUTES=5
DATA_REFRESH_INTERVAL_MINUTES=1
FUNDAMENTAL_REFRESH_HOURS=24
MACRO_REFRESH_HOURS=6
```

## Implementation Priority

### Phase 1: Core Infrastructure (Week 1)
1. Broker abstraction + Zerodha
2. Database schema migration
3. Configuration system
4. Instrument master

### Phase 2: Data Pipeline (Week 1-2)
1. REST + WebSocket data manager
2. Real-time tick → candle aggregation
3. Fundamental data fetcher (NSE/BSE APIs)
4. Option chain fetcher
5. News/sentiment fetcher
6. Macro data fetcher

### Phase 3: Analysis Engines (Week 2-3)
1. Technical indicators (pandas-ta)
2. Pattern recognition
3. Volume profile / VWAP
4. Fundamental ratios & screener
5. Options Greeks & OI analysis
6. Market breadth calculator
7. Sentiment analyzer
8. Macro indicators
9. Composite scorer

### Phase 4: Strategy Framework (Week 3)
1. Base strategy + registry
2. 10+ built-in strategies
3. Custom strategy builder
4. Backtesting engine

### Phase 5: Paper Trading & Risk (Week 3-4)
1. Paper execution engine
2. Portfolio management
3. Risk controls
4. Performance analytics

### Phase 6: Frontend (Week 4)
1. Multi-panel dashboard
2. Live charts with all overlays
3. Strategy builder UI
4. Scanner with alerts
5. Fundamental/Options/Breadth panels
6. Composite score view
7. Backtest visualizer

### Phase 7: Advanced Features (Week 4+)
1. ML regime detection
2. Factor timing
3. Alert engine (Telegram/Email/Push)
4. Report generation
5. Multi-user support