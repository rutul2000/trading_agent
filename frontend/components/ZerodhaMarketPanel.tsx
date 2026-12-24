'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import LiveChart, { type LiveCandle } from './LiveChart';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';

type Instrument = {
  symbol: string; tradingsymbol: string; name: string; exchange: string;
  segment: string; instrument_type: string; token: number; lot_size: number;
  expiry?: string | null; strike?: number | null;
};
type Status = { connected: boolean; ws_connected: boolean; instruments_loaded: number; paper_trading: boolean; live_execution_enabled: boolean };
type Tick = { symbol: string; price: number; volume: number; timestamp: string };

async function api(path: string) {
  const response = await fetch(API + path, { cache: 'no-store' });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export default function ZerodhaMarketPanel() {
  const [status, setStatus] = useState<Status | null>(null);
  const [query, setQuery] = useState('NIFTY');
  const [exchange, setExchange] = useState('NSE');
  const [results, setResults] = useState<Instrument[]>([]);
  const [selected, setSelected] = useState<Instrument[]>([]);
  const [ticks, setTicks] = useState<Record<string, Tick>>({});
  const [active, setActive] = useState('');
  const [candles, setCandles] = useState<LiveCandle[]>([]);
  const [indicators, setIndicators] = useState<Record<string, any>>({});
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(false);

  const refreshStatus = useCallback(async () => {
    try { setStatus(await api('/api/market/status')); }
    catch { setStatus(null); }
  }, []);

  useEffect(() => {
    refreshStatus();
    const timer = window.setInterval(refreshStatus, 5000);
    const params = new URLSearchParams(window.location.search);
    const auth = params.get('zerodha');
    if (auth) {
      setNotice(auth === 'connected' || auth === 'connected_ws_pending'
        ? 'Zerodha login completed. Loading market instruments…'
        : 'Zerodha login failed. Check your API setup and try again.');
      window.history.replaceState({}, '', window.location.pathname);
    }
    return () => window.clearInterval(timer);
  }, [refreshStatus]);

  const search = async () => {
    if (query.trim().length < 2) { setNotice('Enter at least two characters to search.'); return; }
    setLoading(true);
    try {
      const data = await api('/api/market/instruments?q=' + encodeURIComponent(query.trim()) + '&exchange=' + exchange);
      setResults(data.results || []);
      if (!data.results?.length) setNotice('No matching instruments found in the loaded instrument master.');
    } catch (e: any) { setNotice(e.message); }
    finally { setLoading(false); }
  };

  const addInstrument = (item: Instrument) => {
    setSelected(old => old.some(x => x.symbol === item.symbol) ? old : [...old, item]);
    setActive(item.symbol);
    setNotice(item.symbol + ' added to live watchlist.');
  };

  const removeInstrument = (symbol: string) => {
    setSelected(old => old.filter(x => x.symbol !== symbol));
    if (active === symbol) setActive(selected.find(x => x.symbol !== symbol)?.symbol || '');
  };

  useEffect(() => {
    if (!active || !status?.connected) { setCandles([]); setIndicators({}); return; }
    let cancelled = false;
    const load = async () => {
      try {
        await api('/api/data/history?symbol=' + encodeURIComponent(active) + '&timeframe=5minute&days=5');
        const rows = await api('/api/data/candles?symbol=' + encodeURIComponent(active) + '&timeframe=5minute&limit=300');
        if (!cancelled) setCandles(rows);
        const values = await api('/api/analysis/technical/indicators?symbol=' + encodeURIComponent(active) + '&timeframe=5minute&limit=200');
        if (!cancelled) setIndicators(values.error ? {} : values);
      } catch (e: any) {
        if (!cancelled) setNotice('History/analysis: ' + e.message);
      }
    };
    load();
    const timer = window.setInterval(async () => {
      try {
        const values = await api('/api/analysis/technical/indicators?symbol=' + encodeURIComponent(active) + '&timeframe=5minute&limit=200');
        if (!cancelled) setIndicators(values.error ? {} : values);
      } catch { /* Keep the last successful indicator snapshot. */ }
    }, 30000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [active, status?.connected]);

  const subscriptionKey = useMemo(() => selected.map(x => x.symbol).join(','), [selected]);
  useEffect(() => {
    if (!status?.connected) return;
    const wsBase = API.replace(/^http/, 'ws');
    const ws = new WebSocket(wsBase + '/api/data/ws?symbol=_WATCHLIST_');
    ws.onopen = () => {
      if (selected.length) ws.send(JSON.stringify({ action: 'subscribe', symbols: selected.map(x => x.symbol) }));
    };
    ws.onmessage = event => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === 'tick' && msg.data?.symbol) {
          setTicks(old => ({ ...old, [msg.data.symbol]: msg.data }));
        }
      } catch { /* Ignore non-JSON control messages. */ }
    };
    ws.onerror = () => setNotice('Market-data WebSocket error. Check Zerodha connection status.');
    return () => { ws.close(); };
  }, [status?.connected, subscriptionKey]);

  const login = () => { window.location.href = API + '/api/brokers/zerodha/login'; };

  return (
    <section className="panel" style={{ margin: '0 24px 20px' }}>
      <div className="panel-head">
        <div>
          <h2>Zerodha Live Market Data</h2>
          <p>Search the loaded exchange instrument master and add instruments to your live watchlist.</p>
        </div>
        <div className="actions">
          <span className={'pill ' + (status?.ws_connected ? 'good' : 'warn')}>
            {status?.ws_connected ? 'STREAMING' : status?.connected ? 'CONNECTED · WS WAITING' : 'NOT CONNECTED'}
          </span>
          {!status?.connected && <button onClick={login}>Connect Zerodha</button>}
        </div>
      </div>

      <div className="list-row" style={{ gap: 8, flexWrap: 'wrap' }}>
        <select value={exchange} onChange={e => setExchange(e.target.value)}>
          <option>NSE</option><option>BSE</option><option>NFO</option><option>BFO</option><option>CDS</option><option>BCD</option><option>MCX</option>
        </select>
        <input value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => e.key === 'Enter' && search()} placeholder="Search symbol or name" />
        <button onClick={search} disabled={!status?.connected || loading}>{loading ? 'Searching…' : 'Search instruments'}</button>
      </div>

      {!status?.connected && <p className="muted">Create a Kite Connect paid API app, configure the backend credentials, then click Connect Zerodha. The free Personal API plan does not include live or historical market data.</p>}
      {status?.connected && <p className="muted">{status.instruments_loaded.toLocaleString()} instruments loaded · Paper trading ON · Live execution OFF</p>}

      {results.length > 0 && <div style={{ maxHeight: 180, overflowY: 'auto', marginTop: 10 }}>
        {results.map(item => <div className="list-row" key={item.symbol}>
          <div><b>{item.symbol}</b><small>{item.name || item.segment} · {item.instrument_type}{item.expiry ? ' · ' + item.expiry.slice(0, 10) : ''}{item.strike ? ' · ' + item.strike : ''}</small></div>
          <button className="tiny" onClick={() => addInstrument(item)}>Add to watchlist</button>
        </div>)}
      </div>}

      <div style={{ marginTop: 14 }}>
        <h3>Live watchlist</h3>
        {!selected.length ? <p className="empty">Search and add instruments to start streaming live prices.</p> :
          <div className="list-row" style={{ flexWrap: 'wrap', gap: 8 }}>
            {selected.map(item => <button key={item.symbol} className={active === item.symbol ? 'active' : 'secondary'} onClick={() => setActive(item.symbol)}>
              {item.symbol} {ticks[item.symbol] ? '· ' + Number(ticks[item.symbol].price).toFixed(2) : ''}
              <span onClick={e => { e.stopPropagation(); removeInstrument(item.symbol); }}> ×</span>
            </button>)}
          </div>}
      </div>

      {active && <div style={{ marginTop: 18 }}>
        <div className="panel-head"><h3>{active} · 5-minute chart</h3>
          <span className="muted">{ticks[active] ? 'Last tick ' + new Date(ticks[active].timestamp).toLocaleTimeString() : 'Waiting for first tick…'}</span>
        </div>
        <LiveChart symbol={active} timeframe="5minute" initialCandles={candles} />
        <h3>Technical analysis snapshot</h3>
        <div className="grid three">
          {Object.entries(indicators).map(([name, value]: [string, any]) => <div className="list-row" key={name}>
            <div><b>{name}</b><small>{value?.value != null ? Number(value.value).toFixed(2) : '—'}</small></div>
            <span className={'pill ' + (value?.signal === 'bullish' ? 'good' : value?.signal === 'bearish' ? 'bad' : 'warn')}>{value?.signal || 'neutral'}</span>
          </div>)}
        </div>
        {!Object.keys(indicators).length && <p className="muted">Indicators will appear after historical candles are available for this instrument.</p>}
      </div>}
      {notice && <p className="muted" style={{ marginTop: 10 }}>{notice}</p>}
    </section>
  );
}
