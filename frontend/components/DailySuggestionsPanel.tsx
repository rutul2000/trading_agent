'use client';

import { useCallback, useEffect, useState } from 'react';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';

type Suggestion = {
  symbol: string; action: 'BUY' | 'SELL' | 'HOLD'; score: number;
  confidence: number; price: number; rsi: number; ema9: number; ema21: number;
  relative_volume: number; stop_loss_reference: number; target_reference: number;
  reasons: string[]; candle_time: number; data_age_seconds: number;
};
type Result = {
  date: string; provider_connected: boolean; timeframe: string; scanned: number;
  suggestions: Suggestion[]; message?: string; universe_note?: string; method?: string;
  paper_trading: boolean; live_execution_enabled: boolean;
};

export default function DailySuggestionsPanel() {
  const [timeframe, setTimeframe] = useState('5minute');
  const [data, setData] = useState<Result | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const response = await fetch(API + '/api/analysis/daily-suggestions?timeframe=' + timeframe, { cache: 'no-store' });
      if (!response.ok) throw new Error(await response.text());
      setData(await response.json());
    } catch (e: any) { setError(e.message || 'Could not load suggestions.'); }
    finally { setLoading(false); }
  }, [timeframe]);

  useEffect(() => {
    load();
    const timer = window.setInterval(load, 30000);
    return () => window.clearInterval(timer);
  }, [load]);

  const buys = data?.suggestions.filter(x => x.action === 'BUY') || [];
  const sells = data?.suggestions.filter(x => x.action === 'SELL') || [];
  const holds = data?.suggestions.filter(x => x.action === 'HOLD') || [];

  return (
    <section className="panel" style={{ margin: '0 24px 20px' }}>
      <div className="panel-head">
        <div>
          <h2>Today's Stock Suggestions</h2>
          <p>Ranked technical setups from recently updated instruments in your live watchlist.</p>
        </div>
        <div className="actions">
          <select value={timeframe} onChange={e => setTimeframe(e.target.value)}>
            <option value="5minute">Intraday · 5 min</option>
            <option value="15minute">Intraday · 15 min</option>
            <option value="day">Daily · Swing context</option>
          </select>
          <button className="secondary" onClick={load} disabled={loading}>{loading ? 'Scanning…' : 'Refresh'}</button>
        </div>
      </div>
      <div className="list-row" style={{flexWrap:'wrap', gap:10}}>
        <span className="pill good">BUY: {buys.length}</span>
        <span className="pill bad">SELL: {sells.length}</span>
        <span className="pill warn">HOLD: {holds.length}</span>
        <span className="muted">Scanned: {data?.scanned ?? 0}</span>
        <span className="muted">Auto-refresh: 30 sec</span>
      </div>
      {!data?.provider_connected && <p className="muted">{data?.message || 'Connect your market-data provider to generate suggestions.'}</p>}
      {error && <p className="muted">{error}</p>}
      {data?.suggestions?.length ? (
        <div className="table-wrap" style={{marginTop:12}}>
          <table>
            <thead><tr><th>Stock</th><th>Signal</th><th>Score</th><th>Price</th><th>RSI</th><th>Rel. volume</th><th>Stop reference</th><th>Target reference</th><th>Why</th></tr></thead>
            <tbody>
              {data.suggestions.map(item => (
                <tr key={item.symbol}>
                  <td><b>{item.symbol}</b><small>{new Date(item.candle_time * 1000).toLocaleTimeString()}</small></td>
                  <td><span className={'pill ' + (item.action === 'BUY' ? 'good' : item.action === 'SELL' ? 'bad' : 'warn')}>{item.action}</span></td>
                  <td>{item.score}</td><td>{item.price.toFixed(2)}</td><td>{item.rsi.toFixed(1)}</td>
                  <td>{item.relative_volume.toFixed(2)}x</td><td>{item.stop_loss_reference.toFixed(2)}</td><td>{item.target_reference.toFixed(2)}</td>
                  <td><small>{item.reasons.join(' · ')}</small></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : data?.provider_connected && <p className="empty">No eligible fresh candles found. Add NSE stocks to the live watchlist and wait for market data.</p>}
      <p className="muted" style={{marginTop:12}}>
        {data?.method || 'Rule-based technical scoring.'} {data?.universe_note || ''}
        {' '}Suggestions are research signals, not guaranteed predictions. Review liquidity, news, risk and price action before acting.
      </p>
      <p className="muted">Paper trading ON · Live execution OFF. This tab does not place orders.</p>
    </section>
  );
}
