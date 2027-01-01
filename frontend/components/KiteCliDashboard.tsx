'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import LiveChart, { type LiveCandle } from './LiveChart';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';
type Quote = {
  symbol: string; last_price: number; net_change?: number; volume?: number;
  average_price?: number; timestamp?: string; open?: number; high?: number; low?: number; close?: number;
  depth?: { buy?: Array<{ price: number; quantity: number; orders: number }>; sell?: Array<{ price: number; quantity: number; orders: number }> };
};
type Status = { available: boolean; version?: string; authenticated: boolean; api_ok: boolean; config_exists: boolean; paper_trading: boolean; live_execution_enabled: boolean };

async function api(path: string) {
  const response = await fetch(API + path, { cache: 'no-store' });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || response.statusText || 'Request failed');
  return body;
}
async function postApi(path: string, payload: unknown) {
  const response = await fetch(API + path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload), cache: 'no-store',
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || response.statusText || 'Request failed');
  return body;
}
const money = (value?: number) => value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export default function KiteCliDashboard() {
  const [status, setStatus] = useState<Status | null>(null);
  const [watchlist, setWatchlist] = useState(['NSE:RELIANCE', 'NSE:INFY', 'NSE:TCS', 'NSE:HDFCBANK', 'NSE:ICICIBANK', 'NSE:SBIN']);
  const [quotes, setQuotes] = useState<Record<string, Quote>>({});
  const [selected, setSelected] = useState('NSE:RELIANCE');
  const [symbolInput, setSymbolInput] = useState('');
  const [interval, setInterval] = useState('5minute');
  const [candles, setCandles] = useState<LiveCandle[]>([]);
  const [notice, setNotice] = useState('');
  const [loadingHistory, setLoadingHistory] = useState(false);

  const symbolsParam = useMemo(() => watchlist.join(','), [watchlist]);
  const refreshStatus = useCallback(async () => {
    try { setStatus(await api('/api/kite-cli/status')); }
    catch (error: any) { setStatus({ available: false, authenticated: false, api_ok: false, config_exists: false, paper_trading: true, live_execution_enabled: false }); setNotice(error.message); }
  }, []);

  useEffect(() => {
    refreshStatus();
    const timer = window.setInterval(refreshStatus, 15000);
    return () => window.clearInterval(timer);
  }, [refreshStatus]);

  useEffect(() => {
    if (!status?.available || !symbolsParam) return;
    let stopped = false;
    const load = async () => {
      try {
        const data = await api('/api/kite-cli/quote?symbols=' + encodeURIComponent(symbolsParam));
        if (!stopped) setQuotes(data.quotes || {});
      } catch (error: any) {
        if (!stopped) setNotice('Live quote: ' + error.message);
      }
    };
    load();
    const timer = window.setInterval(load, 2000);
    return () => { stopped = true; window.clearInterval(timer); };
  }, [status?.available, symbolsParam]);

  useEffect(() => {
    if (!status?.available || !selected) { setCandles([]); return; }
    let stopped = false;
    const load = async () => {
      setLoadingHistory(true);
      try {
        const days = interval === 'day' ? 90 : 5;
        const data = await api('/api/kite-cli/history?symbol=' + encodeURIComponent(selected) + '&interval=' + interval + '&days=' + days);
        if (!stopped) setCandles(data.candles || []);
      } catch (error: any) {
        if (!stopped) { setCandles([]); setNotice('Historical candles: ' + error.message); }
      } finally {
        if (!stopped) setLoadingHistory(false);
      }
    };
    load();
    return () => { stopped = true; };
  }, [status?.available, selected, interval]);

  const addSymbol = () => {
    const candidate = symbolInput.trim().toUpperCase();
    const qualified = candidate.includes(':') ? candidate : 'NSE:' + candidate;
    if (!/^(NSE|BSE|NFO|BFO|CDS|BCD|MCX):[A-Z0-9&_-]{1,40}$/.test(qualified)) {
      setNotice('Use an exchange-qualified symbol, for example NSE:RELIANCE.');
      return;
    }
    setWatchlist(old => old.includes(qualified) ? old : [...old, qualified].slice(0, 20));
    setSelected(qualified);
    setSymbolInput('');
    setNotice('');
  };

  useEffect(() => {
    if (!status?.available || !status.authenticated || !symbolsParam) return;
    let cancelled = false;
    postApi('/api/kite-cli/ingestion/start', { symbols: watchlist.filter(symbol => symbol !== selected) })
      .then(() => { if (!cancelled) setNotice('Managed live ingestion active for ' + Math.max(0, watchlist.length - 1) + ' background symbols.'); })
      .catch((error: any) => { if (!cancelled) setNotice('Multi-symbol ingestion: ' + error.message); });
    return () => { cancelled = true; };
  }, [status?.available, status?.authenticated, symbolsParam, watchlist, selected]);

  const activeQuote = quotes[selected];

  return (
    <section className="panel" style={{ margin: '16px 24px' }}>
      <div className="panel-head">
        <div>
          <h2>Zerodha Kite CLI · Live Market Dashboard</h2>
          <p>Market data from your locally authenticated Kite CLI session. No Kite Connect API key/secret is used by this adapter.</p>
        </div>
        <div className="actions">
          <span className={'pill ' + (status?.available && status.authenticated && status.api_ok ? 'good' : 'bad')}>
            {status?.available && status.authenticated && status.api_ok ? 'CLI AUTHENTICATED' : 'CLI NOT READY'}
          </span>
          <button className="secondary" onClick={refreshStatus}>Refresh status</button>
        </div>
      </div>

      <div className="metrics" style={{ padding: '8px 0 16px', borderBottom: 'none' }}>
        <div className="metric"><span>Provider</span><b style={{ fontSize: 16 }}>Kite CLI {status?.version || '—'}</b></div>
        <div className="metric"><span>Authentication</span><b style={{ fontSize: 16 }}>{status?.authenticated ? 'Ready' : 'Not authenticated'}</b></div>
        <div className="metric"><span>Market data API</span><b style={{ fontSize: 16 }}>{status?.api_ok ? 'Connected' : 'Unavailable'}</b></div>
        <div className="metric"><span>Execution mode</span><b style={{ fontSize: 16 }}>PAPER ONLY</b></div>
      </div>

      {!status?.available || !status.authenticated ? (
        <p className="muted">The backend cannot reach an authenticated Kite CLI session. Run the FastAPI backend on the same Windows machine where <code>kite --json doctor</code> succeeds, and ensure the CLI executable is on PATH. The dashboard never asks for or stores your token.</p>
      ) : (
        <>
          <div className="list-row" style={{ gap: 8, justifyContent: 'flex-start', flexWrap: 'wrap' }}>
            <input value={symbolInput} onChange={e => setSymbolInput(e.target.value)} onKeyDown={e => e.key === 'Enter' && addSymbol()} placeholder="Add symbol e.g. RELIANCE or NSE:RELIANCE" style={{ minWidth: 260 }} />
            <button className="secondary" onClick={addSymbol}>Add to watchlist</button>
            <span className="muted">Up to 20 symbols · quotes refreshed every 2 seconds · candles ingested for the full watchlist</span>
          </div>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, margin: '12px 0 18px' }}>
            {watchlist.map(item => {
              const q = quotes[item];
              return (
                <button key={item} className={selected === item ? 'active' : 'secondary'} onClick={() => setSelected(item)} style={{ textAlign: 'left' }}>
                  <span>{item}</span><br />
                  <b>{q ? '₹' + money(q.last_price) : '—'}</b>
                  {q?.net_change != null && <small style={{ display: 'block' }}>{q.net_change >= 0 ? '+' : ''}{money(q.net_change)}</small>}
                </button>
              );
            })}
          </div>

          {activeQuote && (
            <div className="grid three" style={{ padding: '0 0 14px' }}>
              <div className="metric"><span>Last traded price</span><b>₹{money(activeQuote.last_price)}</b></div>
              <div className="metric"><span>Day change</span><b style={{ color: (activeQuote.net_change || 0) >= 0 ? 'var(--success)' : 'var(--danger)' }}>{(activeQuote.net_change || 0) >= 0 ? '+' : ''}₹{money(activeQuote.net_change)}</b></div>
              <div className="metric"><span>Traded volume</span><b>{Number(activeQuote.volume || 0).toLocaleString('en-IN')}</b></div>
              <div className="metric"><span>Open / High</span><b style={{ fontSize: 16 }}>₹{money(activeQuote.open)} / ₹{money(activeQuote.high)}</b></div>
              <div className="metric"><span>Low / Prev. close</span><b style={{ fontSize: 16 }}>₹{money(activeQuote.low)} / ₹{money(activeQuote.close)}</b></div>
              <div className="metric"><span>Average price</span><b>₹{money(activeQuote.average_price)}</b></div>
            </div>
          )}

          <div className="panel-head" style={{ marginTop: 12 }}>
            <div><h3>{selected} · Candlestick chart</h3><p>{loadingHistory ? 'Loading historical candles…' : candles.length + ' historical candles'} · CLI live tick stream</p></div>
            <select value={interval} onChange={e => setInterval(e.target.value)}>
              <option value="minute">1 minute</option><option value="3minute">3 minutes</option>
              <option value="5minute">5 minutes</option><option value="15minute">15 minutes</option>
              <option value="30minute">30 minutes</option><option value="60minute">60 minutes</option>
              <option value="day">Daily</option>
            </select>
          </div>
          <LiveChart
            symbol={selected}
            timeframe={interval === 'minute' ? '1minute' : interval}
            initialCandles={candles}
            wsPath={'/api/kite-cli/ws?symbol=' + encodeURIComponent(selected)}
          />

          {activeQuote?.depth && (
            <div className="grid two" style={{ padding: '12px 0 0' }}>
              <div className="panel" style={{ margin: 0 }}>
                <h3>Top 5 bids</h3>
                {(activeQuote.depth.buy || []).map((level, index) => <div className="list-row" key={index}><b>₹{money(level.price)}</b><span>{Number(level.quantity).toLocaleString('en-IN')} qty · {level.orders} orders</span></div>)}
              </div>
              <div className="panel" style={{ margin: 0 }}>
                <h3>Top 5 asks</h3>
                {(activeQuote.depth.sell || []).map((level, index) => <div className="list-row" key={index}><b>₹{money(level.price)}</b><span>{Number(level.quantity).toLocaleString('en-IN')} qty · {level.orders} orders</span></div>)}
              </div>
            </div>
          )}
          <p className="muted" style={{ marginTop: 12 }}>Market data only. The CLI adapter exposes read-only resolve, quote, historical candle and tick-stream commands; it cannot place orders. BUY/SELL signals must be treated as research, not guaranteed outcomes.</p>
        </>
      )}
      {notice && <p className="muted" style={{ marginTop: 10 }}>{notice}</p>}
    </section>
  );
}
