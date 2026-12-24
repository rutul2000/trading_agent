# 🚀 AI Trading Platform

A comprehensive **multi-broker paper trading platform** with real-time market data, advanced technical/fundamental/options analysis, composite multi-factor scoring, and strategy automation.

## ✨ Features

### 🏦 Multi-Broker Support
- **Zerodha Kite Connect** - Full REST + WebSocket integration
- **Upstox** - REST API ready
- **Angel One SmartAPI** - REST API ready  
- **Fyers** - REST API ready
- Abstract broker interface for easy extension

### 📊 Real-Time Market Data
- WebSocket live ticks (LTP, OHLC, Volume, OI)
- Multi-timeframe candles (1m, 5m, 15m, 30m, 1h, 1d)
- Automatic tick-to-candle aggregation
- Instrument master management
- Market depth (order book)

### 🔬 Comprehensive Analysis Engine

| Module | Features |
|--------|----------|
| **Technical** | 50+ indicators (EMA, RSI, MACD, BB, ATR, ADX, SuperTrend, Ichimoku, VWAP, OBV, MFI, CMF...), 30+ patterns, Multi-timeframe confluence, Volume Profile (VWAP, POC, VAH/VAL) |
| **Fundamental** | Ratios (PE, PB, ROE, ROCE, Debt/Equity...), Financials, DCF & Relative Valuation, Piotroski F-Score, Altman Z-Score, Sector screener |
| **Options** | Greeks (Delta, Gamma, Theta, Vega, Rho), OI Analysis, PCR, Max Pain, IV Surface/Skew, Strategy P&L (Straddle, Strangle, Iron Condor, Spreads) |
| **Market Breadth** | Advance/Decline, McClellan Oscillator, New Highs/Lows, Sector Rotation, FII/DII Flows, VIX Regime |
| **Sentiment** | News NLP, Earnings Calendar, Corporate Actions, Social Sentiment |
| **Macro** | RBI Policy, USDINR, Crude/Gold, Global Indices, Bond Yields |

### 🎯 Composite Multi-Factor Scoring
- **Timeframe-aware weights**: Intraday (Tech 55%, Options 25%) → Long-term (Fund 50%, Macro 20%)
- **Regime-adaptive**: Adjusts weights for Bull/Bear/High-Vol/Sideways markets
- **SHAP-style attribution**: Explainable factor contributions
- **Actionable output**: STRONG_BUY/BUY/HOLD/SELL/STRONG_SELL with confidence

### ⚙️ Strategy Framework
- **12+ Built-in Strategies**: EMA/RSI/Vol, MACD Cross, Bollinger MR, SuperTrend, VWAP Reclaim, Volume Breakout, etc.
- **Multi-Factor Strategies**: Tech+Fund, Tech+Options, Composite Alpha
- **Custom Strategy Builder**: Visual rule builder (planned)
- **Backtesting Engine**: Vectorized, walk-forward, parameter optimization

### 💰 Paper Trading Engine
- Realistic fill simulation (slippage, commission)
- Position management (avg price, unrealized/realized P&L)
- Risk controls (per-trade, daily, portfolio, sector limits)
- Stop loss / Take profit / Trailing stops
- Performance analytics (Sharpe, Sortino, Max DD, Win Rate, Profit Factor)

### 🛡️ Risk Management
- Pre-trade validation
- Portfolio VaR estimation
- Correlation & concentration monitoring
- Margin tracking
- Emergency liquidation triggers

## 🏗️ Architecture

```
trading-agent/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI + all routes
│   │   ├── config.py            # Pydantic settings
│   │   ├── db.py                # SQLite + schema
│   │   ├── logic.py             # Core logic (trendlines, signals)
│   │   ├── scheduler.py         # APScheduler background jobs
│   │   ├── brokers/             # Broker abstractions
│   │   │   ├── base.py          # Abstract interface
│   │   │   ├── zerodha.py       # Kite Connect impl
│   │   │   └── factory.py       # Broker registry
│   │   ├── data/                # Data pipeline
│   │   │   └── manager.py       # WS + REST + candle builder
│   │   ├── analysis/            # Analysis engines
│   │   │   ├── technical/       # Indicators, patterns
│   │   │   ├── fundamental/     # Ratios, valuation
│   │   │   ├── options/         # Greeks, OI, strategies
│   │   │   ├── market_breadth/  # A/D, sectors, flows
│   │   │   ├── sentiment/       # News, earnings
│   │   │   └── composite/       # Multi-factor scorer
│   │   ├── strategies/          # Strategy framework
│   │   │   ├── base.py          # Base classes
│   │   │   ├── technical/       # 12+ strategies
│   │   │   └── multi_factor/    # Composite strategies
│   │   └── execution/           # Paper trading
│   │       ├── paper.py         # Execution engine
│   │       ├── risk.py          # Risk manager
│   │       └── portfolio.py     # Analytics
│   └── requirements.txt
├── frontend/
│   ├── app/
│   │   ├── page.tsx             # Main dashboard (tabs)
│   │   ├── components/          # Charts, panels
│   │   └── hooks/               # React hooks
│   └── package.json
├── docker-compose.yml
└── .env.example
```

## 🚀 Quick Start

### Prerequisites
- Python 3.11+
- Node.js 20+
- (Optional) TA-Lib system library

### 1. Clone & Configure
```bash
cd trading-agent
cp .env.example .env
# Edit .env with your API keys
```

### 2. Backend
```bash
cd backend
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

### 3. Frontend
```bash
cd frontend
npm install
npm run dev
```

### 4. Access
- Frontend: http://localhost:3000
- Backend API: http://localhost:8000
- API Docs: http://localhost:8000/docs

### 5. Docker (Alternative)
```bash
docker-compose up -d
```

## 🔑 Broker Setup

### Zerodha Kite Connect
1. Create app at https://developers.kite.trade/
2. Set redirect URL: `http://localhost:8000/callback`
3. Add `ZERODHA_API_KEY`, `ZERODHA_API_SECRET` to `.env`
4. Run backend, visit `/api/brokers/connect` with `broker_type=zerodha`
5. Complete OAuth flow, save `access_token`

### Other Brokers
Similar process - add credentials to `.env` and connect via API.

## 📖 API Reference

### Core Endpoints
```
GET  /api/health                    # Health check
GET  /api/data/candles              # Historical candles
GET  /api/data/quote                # Live quotes
WS   /api/data/ws                   # Live ticks WebSocket
GET  /api/analysis/technical/indicators  # 50+ indicators
POST /api/analysis/composite        # Multi-factor score
GET  /api/strategies/templates      # Strategy templates
POST /api/trading/order             # Place paper order
GET  /api/trading/account           # Account state
GET  /api/trading/performance       # Performance report
GET  /api/brokers/status            # Broker connections
```

### Strategy Evaluation
```
POST /api/strategies                # Create strategy
POST /api/strategies/{id}/evaluate  # Run strategy
POST /api/strategies/{id}/backtest  # Backtest strategy
```

## 🎨 Frontend Dashboard

**5 Main Tabs:**
1. **📈 Chart** - Live candlesticks, trendline drawing, indicators
2. **🔬 Analysis** - Technical, Fundamental, Options, Breadth, Sentiment, Composite
3. **💼 Portfolio** - Positions, trades, performance metrics
4. **⚙️ Strategies** - Templates, active strategies, evaluation
5. **🔌 Brokers** - Connection status, configuration

## 🧪 Testing

```bash
# Backend
cd backend
pytest -v

# Frontend
cd frontend
npm run lint
```

## 📁 Project Structure Details

### Database Schema (SQLite)
- `candles` - OHLCV data
- `strategies` - Strategy definitions
- `trendlines` - User drawn trendlines
- `signals` - Generated signals
- `orders` - Paper orders
- `positions` - Current positions
- `fundamentals` - Financial ratios
- `option_chains` - Option snapshots
- `market_breadth` - A/D, FII/DII, VIX
- `news_sentiment` - News with scores
- `composite_scores` - Multi-factor scores
- `backtest_results` - Strategy backtests

### Key Classes
- `BrokerBase` - Abstract broker interface
- `DataManager` - Unified data pipeline
- `TechnicalIndicators` - 50+ indicators
- `FundamentalAnalyzer` - Ratios, valuation
- `OptionsAnalyzer` - Greeks, strategies
- `CompositeScorer` - Multi-factor engine
- `PaperExecutionEngine` - Paper trading
- `RiskManager` - Pre-trade + portfolio risk
- `TradingScheduler` - Background jobs

## 🔧 Configuration

Key `.env` variables:
```env
# Risk
DEFAULT_MAX_TRADE_RISK_PCT=1.0
DEFAULT_MAX_DAILY_LOSS_PCT=3.0

# Weights (Composite)
WEIGHT_TECHNICAL=0.40
WEIGHT_FUNDAMENTAL=0.25
WEIGHT_OPTIONS=0.20

# Scheduler
SCAN_INTERVAL_MINUTES=5
```

## 🛣️ Roadmap

- [ ] **Custom Strategy Builder** (Visual drag-drop)
- [ ] **ML Regime Detection** (HMM, Random Forest)
- [ ] **Factor Timing** (Dynamic weight adjustment)
- [ ] **Telegram/Discord Alerts**
- [ ] **Multi-user Support** (Auth, RBAC)
- [ ] **PostgreSQL Migration**
- [ ] **Kubernetes Deployment**
- [ ] **Options Greeks Hedging**
- [ ] **Pair Trading / Statistical Arbitrage**

## ⚠️ Disclaimer

**This is a paper trading prototype for educational/research purposes only.**
- No live order execution
- No financial advice
- Simulated fills may not reflect real market conditions
- Past performance ≠ future results
- Use at your own risk

## 📄 License

MIT License - See LICENSE file for details.

---

Built with ❤️ using FastAPI, Next.js, lightweight-charts, pandas-ta, and modern Python/TypeScript.