'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import TradingChart from '../components/TradingChart';
import LiveChart from '../components/LiveChart';
import DailySuggestionsPanel from '../components/DailySuggestionsPanel';
import KiteCliDashboard from '../components/KiteCliDashboard';
import type { Candle, Trendline } from '../components/TradingChart';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';
const FOOTER_TEXT = 'Prototype - Paper trading only - No financial advice - Multi-broker ready - Comprehensive analysis';

type Signal = { id: number; symbol: string; action: string; status: string; reason: string; created_at: number; ai_decision: string };
type Order = { id: number; symbol: string; side: string; quantity: number; price: number; status: string; created_at: number };
type Position = { symbol: string; quantity: number; average_price: number; current_price?: number; unrealized_pnl?: number };
type Account = { cash: number; equity: number; daily_pnl: number; total_pnl: number; max_drawdown: number; positions: Record<string, Position> };
type BrokerStatus = Record<string, { connected: boolean; ws_connected: boolean; name: string }>;
type IndicatorResult = { value: any; signal: string; metadata: any };

async function req(path: string, init?: RequestInit) {
  const r = await fetch(API + path, { ...init, headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) } });
  if (!r.ok) throw new Error((await r.text()) || r.statusText);
  return r.json();
}

// Helper functions for conditional rendering
function renderSuggestions(suggestions: any[], onSave: (suggestion: any) => void) {
  if (suggestions.length === 0) return null;
  return (
    <section className="panel">
      <h2>Suggested Trendline Candidates</h2>
      <p className="muted">Pivot-based heuristic suggestions. Inspect before enabling; these are not AI predictions.</p>
      {suggestions.map((s, i) => (
        <div className="list-row" key={i}>
          <div><b>{s.name}</b><small>{s.basis} - {s.crossing} &gt; {s.action}</small></div>
          <button className="tiny" onClick={() => onSave(s)}>Save &amp;amp; monitor</button>
        </div>
      ))}
    </section>
  );
}

function formatIndicatorValue(value: unknown): string {
  if (value === null || value === undefined) return 'N/A';
  if (typeof value === 'number') return Number.isFinite(value) ? value.toFixed(2) : 'N/A';
  if (typeof value === 'string' || typeof value === 'boolean') return String(value);
  if (Array.isArray(value)) return value.map(formatIndicatorValue).join(', ');
  if (typeof value === 'object') {
    return Object.entries(value as Record<string, unknown>)
      .map(([key, nested]) => `${key}: ${formatIndicatorValue(nested)}`)
      .join(' · ');
  }
  return String(value);
}

function renderIndicators(indicators: Record<string, IndicatorResult>) {
  if (Object.keys(indicators).length === 0) return null;
  return (
    <section className="panel">
      <h2>Technical Indicators</h2>
      <div style={{display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: '12px'}}>
        {Object.entries(indicators).map(([name, ind]) => (
          <div key={name} className="list-row" style={{padding: '12px', background: 'var(--bg)', borderRadius: '8px', border: '1px solid var(--border)'}}>
            <div>
              <b>{name}</b>
              <small>{ind.signal.toUpperCase()} - {formatIndicatorValue(ind.value)}</small>
            </div>
            <span className={`pill ${ind.signal === 'bullish' ? 'good' : ind.signal === 'bearish' ? 'bad' : 'warn'}`}>
              {ind.signal}
            </span>
          </div>
        ))}
      </div>
    </section>
  );
}

export default function Home() {
  // Core state
  const [candles, setCandles] = useState<Candle[]>([]);
  const [lines, setLines] = useState<Trendline[]>([]);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [positions, setPositions] = useState<Position[]>([]);
  const [account, setAccount] = useState<Account | null>(null);
  const [brokers, setBrokers] = useState<BrokerStatus>({});
  const [indicators, setIndicators] = useState<Record<string, IndicatorResult>>({});
  
  // UI state
  const [drawing, setDrawing] = useState(false);
  const [pending, setPending] = useState<{ time: number; price: number } | null>(null);
  const [symbol, setSymbol] = useState('RELIANCE');
  const [nseSymbols, setNseSymbols] = useState<string[]>([]);
  const [timeframe, setTimeframe] = useState('5minute');
  const [crossing, setCrossing] = useState('below');
  const [action, setAction] = useState('BUY');
  const [mode, setMode] = useState('candle_close');
  const [confirmation, setConfirmation] = useState('none');
  const [buffer, setBuffer] = useState('0');
  const [lineName, setLineName] = useState('Manual trendline');
  const [status, setStatus] = useState('Connecting...');
  const [settings, setSettings] = useState<Record<string, string>>({});
  const [strategies, setStrategies] = useState<any[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [suggestions, setSuggestions] = useState<any[]>([]);
  const [activeTab, setActiveTab] = useState<'chart' | 'analysis' | 'portfolio' | 'strategies' | 'brokers' | 'suggestions'>('chart');
  
  // Analysis state
  const [fundamental, setFundamental] = useState<any>(null);
  const [optionsData, setOptionsData] = useState<any>(null);
  const [breadthData, setBreadthData] = useState<any>(null);
  const [sentimentData, setSentimentData] = useState<any>(null);
  const [compositeScore, setCompositeScore] = useState<any>(null);
  
  const refresh = useCallback(async () => {
    try {
      const [c, l, s, o, p, a, st, str, br] = await Promise.all([
        req(`/api/data/candles?symbol=${symbol}&timeframe=${timeframe}&limit=300`),
        req('/api/trendlines'),
        req('/api/signals'),
        req('/api/orders'),
        req('/api/trading/positions'),
        req('/api/trading/account'),
        req('/api/settings'),
        req('/api/strategies'),
        req('/api/brokers/status'),
      ]);
      setCandles(c);
      setLines(l.filter((x: Trendline) => x.symbol === symbol && x.timeframe === timeframe));
      setSignals(s);
      setOrders(o);
      setPositions(p);
      setAccount(a);
      setSettings(st);
      setStrategies(str);
      setBrokers(br);
      setStatus('Connected');
    } catch (e: any) {
      setStatus('Backend unavailable: ' + e.message);
    }
  }, [symbol, timeframe]);

  useEffect(() => {
    fetch(API + '/api/analysis/universe', { cache: 'no-store' })
      .then(r => r.ok ? r.json() : Promise.reject(new Error('NSE universe unavailable')))
      .then(data => setNseSymbols(Array.isArray(data.symbols) ? data.symbols : []))
      .catch(err => console.error('NSE universe:', err));
  }, []);

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, 5000);
    return () => clearInterval(id);
  }, [refresh]);

  // Load indicators when symbol/timeframe changes
  useEffect(() => {
    req(`/api/analysis/technical/indicators?symbol=${symbol}&timeframe=${timeframe}&limit=200`)
      .then(setIndicators)
      .catch(console.error);
  }, [symbol, timeframe]);

  // Drawing handler
  const drawn = async (a: { time: number; price: number }, b: { time: number; price: number }) => {
    setDrawing(false);
    setPending(a);
    try {
      await req('/api/trendlines', {
        method: 'POST',
        body: JSON.stringify({ name: lineName, symbol, timeframe, t1: a.time, p1: a.price, t2: b.time, p2: b.price, crossing, action, trigger_mode: mode, buffer_pct: Number(buffer), confirmation, enabled: true })
      });
      setNotice('Trendline saved and monitoring enabled.');
      await refresh();
    } catch (e: any) {
      setNotice(e.message);
    }
  };

  const evalLines = async () => {
    setBusy(true);
    try {
      const r = await req('/api/trendlines/evaluate', { method: 'POST' });
      setNotice(r.triggered.length ? `${r.triggered.length} trendline trigger(s) evaluated.` : 'No new trendline crossings.');
      await refresh();
    } catch (e: any) {
      setNotice(e.message);
    } finally {
      setBusy(false);
    }
  };

  const advance = async () => {
    await req('/api/demo/advance', { method: 'POST' });
    await refresh();
    await evalLines();
  };

  const suggestLines = async () => {
    try {
      const r = await req(`/api/trendlines/suggest?symbol=${symbol}&timeframe=${timeframe}`);
      setSuggestions(r.suggestions || []);
      setNotice(r.note || 'Trendline candidates generated. Review before saving.');
    } catch (e: any) {
      setNotice(e.message);
    }
  };

  const saveSuggestion = async (s: any) => {
    const { basis, ...payload } = s;
    await req('/api/trendlines', { method: 'POST', body: JSON.stringify(payload) });
    setSuggestions(prev => prev.filter(x => x !== s));
    await refresh();
    setNotice('Suggested trendline saved and monitoring enabled.');
  };

  const addStrategy = async () => {
    await req('/api/strategies', { method: 'POST', body: JSON.stringify({ name: 'EMA 9/21 + RSI + Volume', symbol, timeframe, config: { ema_fast: 9, ema_slow: 21, rsi_period: 14, rsi_buy: 55, rsi_sell: 45 } }) });
    await refresh();
    setNotice('Example strategy added.');
  };

  const evaluateStrategy = async () => {
    const r = await req(`/api/strategy/evaluate?symbol=${symbol}&timeframe=${timeframe}&quantity=1`, { method: 'POST' });
    setNotice(`Checked ${r.strategies_checked} strategies; ${r.results.length} signal(s).`);
    await refresh();
  };

  const toggle = async () => {
    const paused = settings.manual_pause === 'true';
    await req(paused ? '/api/resume' : '/api/emergency-stop', { method: 'POST' });
    await refresh();
    setNotice(paused ? 'Paper entries resumed.' : 'Emergency stop enabled: new entries paused.');
  };

  // Analysis functions
  const loadFundamental = async () => {
    try {
      // In production, this would fetch real fundamental data
      setNotice('Fundamental analysis requires data source configuration.');
    } catch (e: any) { setNotice(e.message); }
  };

  const loadOptions = async () => {
    try {
      setNotice('Options analysis requires option chain data.');
    } catch (e: any) { setNotice(e.message); }
  };

  const loadBreadth = async () => {
    try {
      setNotice('Market breadth requires data source.');
    } catch (e: any) { setNotice(e.message); }
  };

  const loadComposite = async () => {
    try {
      const tech = indicators;
      const result = await req('/api/analysis/composite', {
        method: 'POST',
        body: JSON.stringify({
          symbol, timeframe: 'swing',
          technical: Object.fromEntries(Object.entries(tech).map(([k, v]) => [k, v.value])),
          fundamental: {}, options: {}, sentiment: {}, macro: {}
        })
      });
      setCompositeScore(result);
      setNotice('Composite score computed.');
    } catch (e: any) { setNotice(e.message); }
  };

  return (
    <main className="shell">
      <header className="top">
        <div>
          <div className="eyebrow">MULTI-BROKER  PAPER TRADING  v2.0</div>
          <h1>AI Trading Platform</h1>
          <p>Live data + Technical + Fundamental + Options + Sentiment + Composite Scoring</p>
        </div>
        <div className="status">
          <span className="dot" />
          {status}
        </div>
      </header>

      <section className="metrics">
        <div className="metric"><span>Equity</span><b>+{account?.equity?.toLocaleString() || '+?'}</b></div>
        <div className="metric"><span>Cash</span><b>+{account?.cash?.toLocaleString() || '+?'}</b></div>
        <div className="metric"><span>Day P&amp;L</span><b style={{color: (account?.daily_pnl || 0) >= 0 ? 'var(--success)' : 'var(--danger)'}}>+{(account?.daily_pnl || 0).toLocaleString()}</b></div>
        <div className="metric"><span>Total P&amp;L</span><b style={{color: (account?.total_pnl || 0) >= 0 ? 'var(--success)' : 'var(--danger)'}}>+{(account?.total_pnl || 0).toLocaleString()}</b></div>
        <div className="metric"><span>Drawdown</span><b>{(account?.max_drawdown || 0).toFixed(2)}%</b></div>
        <div className="metric"><span>Positions</span><b>{positions?.length || 0}</b></div>
        <div className="metric"><span>Brokers</span><b>{Object.values(brokers).filter(b => b.connected).length}/{Object.keys(brokers).length || 4}</b></div>
      </section>

      <KiteCliDashboard />

      {/* Tabs */}
      <div className="tabs" style={{padding: '0 24px'}}>
        <button className={`tab ${activeTab === 'chart' ? 'active' : ''}`} onClick={() => setActiveTab('chart')}>+ Chart</button>
        <button className={`tab ${activeTab === 'analysis' ? 'active' : ''}`} onClick={() => setActiveTab('analysis')}>+ Analysis</button>
        <button className={`tab ${activeTab === 'portfolio' ? 'active' : ''}`} onClick={() => setActiveTab('portfolio')}>+ Portfolio</button>
        <button className={`tab ${activeTab === 'strategies' ? 'active' : ''}`} onClick={() => setActiveTab('strategies')}>+ Strategies</button>
        <button className={`tab ${activeTab === 'brokers' ? 'active' : ''}`} onClick={() => setActiveTab('brokers')}>+ Brokers</button>
        <button className={`tab ${activeTab === 'suggestions' ? 'active' : ''}`} onClick={() => setActiveTab('suggestions')}>All NSE Scanner</button>
      </div>

      {activeTab === 'suggestions' && <DailySuggestionsPanel />}

      {/* Chart Tab */}
      {activeTab === 'chart' && (
        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>Market Chart</h2>
              <p>Live candles  {symbol}  {timeframe}</p>
            </div>
            <div className="actions">
              <select value={symbol} onChange={e => setSymbol(e.target.value)}>
                {(nseSymbols.length ? nseSymbols : ['RELIANCE','INFY','TCS','HDFCBANK']).map(item => <option key={item} value={item}>{item}</option>)}
              </select>
              <select value={timeframe} onChange={e => setTimeframe(e.target.value)}>
                <option value="1minute">1 minute</option><option value="5minute">5 minutes</option>
                <option value="15minute">15 minutes</option><option value="day">Daily</option>
              </select>
              <button className={drawing ? 'active' : ''} onClick={() => { setDrawing(!drawing); setPending(null); }}>
                {drawing ? 'Cancel drawing' : '+ Draw trendline'}
              </button>
              <button className="secondary" onClick={suggestLines}>Suggest lines</button>
              <button className="secondary" onClick={loadComposite}>Composite Score</button>
            </div>
          </div>
          <TradingChart candles={candles} lines={lines} drawing={drawing} onDraw={drawn} />
          <div className="chart-bottom">
            <span>Blue line = BUY rule  Amber line = SELL rule</span>
            <button className="secondary" onClick={advance}>+ Add demo candle &amp; evaluate</button>
          </div>
      {renderSuggestions(suggestions, saveSuggestion)}

      {/* Indicators Panel */}
      {renderIndicators(indicators)}
      </section>
        )}

      {/* Analysis Tab */}
      {activeTab === 'analysis' && (
        <div className="grid three">
          <div className="panel">
            <div className="panel-head"><h2>+ Fundamental</h2><div className="actions"><button className="secondary" onClick={loadFundamental}>Load</button></div></div>
            {fundamental ? (
              <pre style={{fontSize: 11, overflow: 'auto'}}>{JSON.stringify(fundamental, null, 2)}</pre>
            ) : (
              <p className="muted">Click Load to fetch fundamental ratios, financials, valuation, and quality scores.</p>
            )}
          </div>

          <div className="panel">
            <div className="panel-head"><h2>+ Options Flow</h2><div className="actions"><button className="secondary" onClick={loadOptions}>Load</button></div></div>
            {optionsData ? (
              <pre style={{fontSize: 11, overflow: 'auto'}}>{JSON.stringify(optionsData, null, 2)}</pre>
            ) : (
              <p className="muted">Option chain analysis: PCR, Max Pain, IV Rank, Greeks, Strategy suggestions.</p>
            )}
          </div>

          <div className="panel">
            <div className="panel-head"><h2>+ Sentiment</h2><div className="actions"><button className="secondary" onClick={() => setNotice('News API needed')}>Load</button></div></div>
            <p className="muted">News sentiment, earnings calendar, corporate actions, social sentiment.</p>
          </div>

          <div className="panel">
            <div className="panel-head"><h2>++? Market Breadth</h2><div className="actions"><button className="secondary" onClick={loadBreadth}>Load</button></div></div>
            {breadthData ? (
              <pre style={{fontSize: 11, overflow: 'auto'}}>{JSON.stringify(breadthData, null, 2)}</pre>
            ) : (
              <p className="muted">Advance/Decline, Sector Rotation, FII/DII flows, VIX regime.</p>
            )}
          </div>

          <div className="panel">
            <div className="panel-head"><h2>+? Macro</h2></div>
            <p className="muted">RBI policy, USDINR, Crude, Gold, Global indices, Bond yields.</p>
          </div>

          <div className="panel" style={{gridColumn: 'span 3'}}>
            <div className="panel-head"><h2>+? Composite Score</h2><div className="actions"><button className="secondary" onClick={loadComposite}>Compute</button></div></div>
            {compositeScore ? (
              <div style={{display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: '16px'}}>
                <div className="list-row" style={{padding: '16px', background: 'var(--bg)', borderRadius: '8px', border: '1px solid var(--border)'}}>
                  <div><small>COMPOSITE</small><b style={{fontSize: 28}}>{compositeScore.composite_score}</b></div>
                  <span className={`pill ${compositeScore.action.includes('BUY') ? 'good' : compositeScore.action.includes('SELL') ? 'bad' : 'warn'}`}>
                    {compositeScore.action}
                  </span>
                </div>
                <div style={{padding: '12px', background: 'var(--bg)', borderRadius: '8px', border: '1px solid var(--border)'}}>
                  <b>Regime:</b> {compositeScore.regime}<br/>
                  <b>Confidence:</b> {(compositeScore.confidence * 100).toFixed(0)}%<br/>
                  <b>Key Drivers:</b> {compositeScore.key_drivers.join(', ')}
                </div>
                <div style={{padding: '12px', background: 'var(--bg)', borderRadius: '8px', border: '1px solid var(--border)'}}>
                  <b>Factor Breakdown:</b><br/>
                  {Object.entries(compositeScore.factor_breakdown).map(([k, v]) => (
                    <div key={k} style={{fontSize: 12}}>{k}: <b>{(v as number).toFixed(1)}</b></div>
                  ))}
                </div>
              </div>
            ) : (
              <p className="muted">Multi-factor scoring: Technical 40% + Fundamental 25% + Options 20% + Sentiment 10% + Macro 5%</p>
            )}
          </div>
        </div>
      )}

      {/* Portfolio Tab */}
      {activeTab === 'portfolio' && (
        <div className="grid two">
          <div className="panel">
            <h2>Positions</h2>
            {positions.length === 0 ? (
              <p className="empty">No open positions</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Symbol</th><th>Qty</th><th>Avg Price</th><th>Current</th><th>Unrealized P&amp;L</th><th>Value</th></tr></thead>
                  <tbody>
                    {positions.map(p => (
                      <tr key={p.symbol}>
                        <td><b>{p.symbol}</b></td>
                        <td>{p.quantity}</td>
                        <td>+{p.average_price.toFixed(2)}</td>
                        <td>{p.current_price ? `+${p.current_price.toFixed(2)}` : '+?'}</td>
                        <td style={{color: (p.unrealized_pnl || 0) >= 0 ? 'var(--success)' : 'var(--danger)'}}>
                          {p.unrealized_pnl ? `+${p.unrealized_pnl.toFixed(2)}` : '+?'}
                        </td>
                        <td>{p.current_price && p.quantity ? `+${(p.current_price * p.quantity).toLocaleString()}` : '+?'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="panel">
            <h2>Recent Trades</h2>
            {orders.length === 0 ? (
              <p className="empty">No trades yet</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Time</th><th>Side</th><th>Symbol</th><th>Qty</th><th>Price</th><th>Status</th></tr></thead>
                  <tbody>
                    {orders.slice(0, 20).map(o => (
                      <tr key={o.id}>
                        <td>{new Date(o.created_at * 1000).toLocaleTimeString()}</td>
                        <td><span className={`pill ${o.side === 'BUY' ? 'good' : 'bad'}`}>{o.side}</span></td>
                        <td>{o.symbol}</td>
                        <td>{o.quantity}</td>
                        <td>+{o.price.toFixed(2)}</td>
                        <td><span className="pill good">{o.status}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="panel" style={{gridColumn: 'span 2'}}>
            <h2>Performance</h2>
            <div style={{display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '16px'}}>
              <div className="metric"><span>Total Return</span><b style={{color: (account?.total_pnl || 0) >= 0 ? 'var(--success)' : 'var(--danger)'}}>{((account?.total_pnl || 0) / (account?.equity || 1) * 100).toFixed(2)}%</b></div>
              <div className="metric"><span>Sharpe Ratio</span><b>+?</b></div>
              <div className="metric"><span>Max Drawdown</span><b>{(account?.max_drawdown || 0).toFixed(2)}%</b></div>
              <div className="metric"><span>Win Rate</span><b>+?</b></div>
            </div>
          </div>
        </div>
      )}

      {/* Strategies Tab */}
      {activeTab === 'strategies' && (
        <div className="grid two">
          <div className="panel">
            <div className="panel-head"><h2>Strategy Templates</h2></div>
            <div style={{display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: '12px'}}>
              {Object.entries(StrategyRegistry.getTemplates?.() || {}).map(([key, tmpl]) => (
                <div key={key} className="list-row" style={{padding: '16px', background: 'var(--bg)', borderRadius: '8px', border: '1px solid var(--border)', flexDirection: 'column', alignItems: 'flex-start'}}>
                  <b>{tmpl.name}</b>
                  <small>{tmpl.description}</small>
                  <div style={{marginTop: 8, fontSize: 11, color: 'var(--text-muted)'}}>
                    Type: {tmpl.type}  Params: {Object.entries(tmpl.parameters || {}).map(([k, v]) => `${k}=${v}`).join(', ')}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="panel">
            <h2>Active Strategies</h2>
            {strategies.length === 0 ? (
              <p className="empty">No strategies configured.</p>
            ) : (
              strategies.map(s => (
                <div className="list-row" key={s.id}>
                  <div><b>{s.name}</b><small>{s.symbol}  {s.timeframe}  {JSON.stringify(s.config)}</small></div>
                  <span className={`pill ${s.enabled ? 'good' : ''}`}>{s.enabled ? 'ENABLED' : 'OFF'}</span>
                </div>
              ))
            )}
            <button className="secondary full" style={{marginTop: 16}} onClick={addStrategy}>+ Add Example Strategy</button>
            <button className="secondary full" style={{marginTop: 8}} onClick={evaluateStrategy}>Evaluate Strategies</button>
          </div>
        </div>
      )}

      {/* Brokers Tab */}
      {activeTab === 'brokers' && (
        <div className="grid three">
          {Object.entries({
            zerodha: { name: 'Zerodha Kite Connect', color: '#007bff' },
            upstox: { name: 'Upstox', color: '#28a745' },
            angelone: { name: 'Angel One SmartAPI', color: '#ff6b00' },
            fyers: { name: 'Fyers', color: '#6f42c1' }
          }).map(([key, info]) => (
            <div key={key} className="panel" style={{borderLeft: `4px solid ${info.color}`}}>
              <h3>{info.name}</h3>
              <p className="muted" style={{marginBottom: 12}}>{brokers[key]?.connected ? 'Connected' : 'Not configured'}</p>
              <div style={{display: 'flex', gap: 8, flexWrap: 'wrap'}}>
                <span className={`pill ${brokers[key]?.connected ? 'good' : 'warn'}`}>
                  {brokers[key]?.connected ? 'REST +' : 'REST +'}
                </span>
                <span className={`pill ${brokers[key]?.ws_connected ? 'good' : 'warn'}`}>
                  {brokers[key]?.ws_connected ? 'WS +' : 'WS +'}
                </span>
              </div>
              <button className="secondary full" style={{marginTop: 12}} onClick={() => setNotice(`${info.name} connection requires .env configuration`)}>
                {brokers[key]?.connected ? 'Disconnect' : 'Configure'}
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Trendline Builder */}
      {activeTab === 'chart' && (
        <section className="grid two">
          <div className="panel">
            <h2>Trendline Rule Builder</h2>
            <p className="muted">Configure the action that follows a line crossing.</p>
            <label>Line name<input value={lineName} onChange={e => setLineName(e.target.value)} /></label>
            <div className="form-row">
              <label>Crossing<select value={crossing} onChange={e => setCrossing(e.target.value)}><option value="below">Cross below</option><option value="above">Cross above</option></select></label>
              <label>Action<select value={action} onChange={e => setAction(e.target.value)}><option>BUY</option><option>SELL</option></select></label>
            </div>
            <div className="form-row">
              <label>Trigger<select value={mode} onChange={e => setMode(e.target.value)}><option value="candle_close">Candle close</option><option value="intrabar">Intrabar (simulated)</option></select></label>
              <label>Confirmation<select value={confirmation} onChange={e => setConfirmation(e.target.value)}><option value="none">None</option><option value="volume">Volume</option></select></label>
            </div>
            <label>Crossing buffer (%)<input type="number" min="0" step="0.05" value={buffer} onChange={e => setBuffer(e.target.value)} /></label>
            <button disabled={!drawing} onClick={() => setNotice('Click two points on the chart to finish drawing; the rule settings above will be applied.')}>Drawing instructions</button>
            <p className="small">To create a line: click Draw trendline, then click two anchor points on the chart. Trendline price is projected forward from those points.</p>
          </div>

          <div className="panel">
            <h2>Execution Controls</h2>
            <p className="muted">Paper trading simulator +? no live broker orders.</p>
            <div className="control"><div><b>Automatic paper execution</b><small>Execute validated signals in the simulator</small></div><span className={`pill ${settings.auto_execute === 'true' ? 'good' : 'warn'}`}>{settings.auto_execute === 'true' ? 'ON' : 'OFF'}</span></div>
            <div className="control"><div><b>Manual override / emergency stop</b><small>{settings.manual_pause === 'true' ? 'New entries are paused' : 'New validated entries may execute'}</small></div><button className={settings.manual_pause === 'true' ? '' : 'danger'} onClick={toggle}>{settings.manual_pause === 'true' ? 'Resume' : 'Pause entries'}</button></div>
            <div className="control"><div><b>Live broker execution</b><small>Configure brokers in Brokers tab</small></div><span className="pill warn">PAPER ONLY</span></div>
            <button className="secondary full" onClick={evalLines} disabled={busy}>{busy ? 'Evaluating+' : 'Evaluate trendline crossings now'}</button>
          </div>
        </section>
      )}

      {/* Active Trendlines &amp; Signals */}
      {activeTab === 'chart' && (
        <section className="grid two">
          <div className="panel">
            <h2>Active Trendlines</h2>
            {lines.length === 0 ? <p className="empty">No trendlines yet. Draw one on the chart.</p> : lines.map(l => (
              <div className="list-row" key={l.id}>
                <div><b>#{l.id} {l.name}</b><small>{l.crossing.toUpperCase()} +? {l.action}  {l.trigger_mode}  {l.confirmation}</small></div>
                <button className="tiny" onClick={async () => { await req(`/api/trendlines/${l.id}/toggle`, { method: 'PATCH' }); refresh(); }}>{l.enabled ? 'Disable' : 'Enable'}</button>
                <button className="tiny danger-text" onClick={async () => { await req(`/api/trendlines/${l.id}`, { method: 'DELETE' }); refresh(); }}>Delete</button>
              </div>
            ))}
          </div>

          <div className="panel">
            <h2>Recent Signals</h2>
            {signals.length === 0 ? <p className="empty">No signals generated yet.</p> : signals.slice(0, 8).map(s => (
              <div className="list-row" key={s.id}>
                <div><b>{s.symbol}  {s.action}</b><small>{s.reason}</small></div>
                <span className={`pill ${s.status === 'EXECUTED_PAPER' ? 'good' : 'warn'}`}>{s.status}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {notice && <div className="toast" onClick={() => setNotice('')}>{notice}</div>}
      <footer><span>{FOOTER_TEXT}</span></footer>
    </main>
  );
}

// Mock StrategyRegistry for frontend templates
const StrategyRegistry = {
  getTemplates: () => ({
    EMA_RSI_Volume: { name: 'EMA RSI Volume', description: 'EMA crossover with RSI &amp; volume', type: 'technical', parameters: { ema_fast: 9, ema_slow: 21, rsi_period: 14, rsi_buy: 55, rsi_sell: 45 } },
    MACD_Crossover: { name: 'MACD Crossover', description: 'MACD line crosses signal line', type: 'technical', parameters: { fast: 12, slow: 26, signal: 9 } },
    Bollinger_Mean_Reversion: { name: 'Bollinger Mean Reversion', description: 'Buy at lower band, sell at upper', type: 'technical', parameters: { period: 20, std_dev: 2 } },
    SuperTrend: { name: 'SuperTrend', description: 'ATR-based trend following', type: 'technical', parameters: { period: 10, multiplier: 3 } },
    VWAP_Reclaim: { name: 'VWAP Reclaim', description: 'Intraday VWAP reclaim', type: 'technical', parameters: {} },
    Composite_Alpha: { name: 'Composite Alpha', description: 'Multi-factor composite', type: 'multi_factor', parameters: {} },
  })
};


















