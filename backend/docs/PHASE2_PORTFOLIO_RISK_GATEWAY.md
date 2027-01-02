# Portfolio risk gateway — research-only assessment

## Endpoint
POST /api/quantitative/portfolio/risk-assess accepts holdings, capital, synchronized daily return series, an equity curve, deterministic stress scenarios, liquidity turnover and derivatives margin inputs.

## Controls
- Historical covariance-based portfolio volatility, annualized using a caller-selected period count.
- Maximum and current drawdown from the supplied equity curve.
- Per-scenario P&L and worst stress loss against capital.
- Position liquidation horizon from average daily traded value and a capped participation rate.
- Aggregate derivatives margin utilization against capital.
- Configurable limits; any breached control fails the research gate.

## Input contract
Each holding supplies a unique symbol, LONG/SHORT side, EQUITY/FUTURE/OPTION type, positive notional and positive average daily turnover. FUTURE and OPTION positions must include positive caller-supplied margin. Every holding must have a synchronized return series with at least 20 observations. Every stress scenario must include a percentage shock for every holding.

## Safety and limitations
- Diagnostic gate only: no order quantities, rebalancing, broker access or execution.
- Returns, equity curve, stress shocks, turnover and derivatives margin are caller-supplied and unauthenticated.
- Return timestamps are not accepted or verified; callers must align observations and use a common horizon.
- Historical covariance does not capture all tail dependence or regime changes.
- Liquidity is a turnover-based proxy, not executable depth or market impact.
- Margin is not verified against broker/exchange span, exposure or portfolio margin files.
- execution_allowed is always false; paper trading remains enabled and live execution remains disabled.
