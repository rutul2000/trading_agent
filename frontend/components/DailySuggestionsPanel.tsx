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
  universe?: string; universe_count?: number; data_available?: number;
  history_refresh_success?: number; history_refresh_attempted?: number;
  cache_hit?: boolean; suggestions: Suggestion[]; message?: string;
  universe_note?: string; method?: string;
  paper_trading: boolean; live_execution_enabled: boolean;
};

export default function DailySuggestionsPanel() {
  const [timeframe, setTimeframe] = useState('5minute');
  const [data, setData] = useState<Result | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async (forceRefresh = false) => {
    setLoading(true); setError('');
    try {
      const query = new URLSearchParams({ timeframe, refresh: forceRefresh ? 'true' : 'false' });
      const response = await fetch(API + '/api/analysis/daily-suggestions?' + query.toString(), { cache: 'no-store' });
      if (!response.ok) throw new Error(await response.text());
      setData(await response.json());
    } catch (e: any) { setError(e.message || 'Could not load suggestions.'); }
    finally { setLoading(false); }
  }, [timeframe]);

  useEffect(() => {
    load(false);
    const timer = window.setInterval(() => load(false), 120000);
    return () => window.clearInterval(timer);
  }, [load]);

  const buys = data?.suggestions.filter(x => x.action === 'BUY') || [];
  const sells = data?.suggestions.filter(x => x.action === 'SELL') || [];
  const holds = data?.suggestions.filter(x => x.action === 'HOLD') || [];

  return (
    <section className="panel" style={{ margin: '0 24px 20px' }}>
      <div className="panel-head">
        <div>
          <h2>Today's Stock Suggestions · NIFTY 50</h2>
          <p>Automatically refreshes the official NIFTY 50 constituents and scans available Kite CLI candles.</p>
        </div>
        <div className="actions">
          <select value={timeframe} onChange={e => setTimeframe(e.target.value)}>
            <option value="5minute">Intraday · 5 min</option>
            <option value="15minute">Intraday · 15 min</option>
            <option value="day">Daily · Swing context</option>
          </select>
          <button className="secondary" onClick={() => load(true)} disabled={loading}>{loading ? 'Scanning 50 stocks…' : 'Refresh scan'}</button>
        </div>
      </div>
      <div className="list-row" style={{flexWrap:'wrap', gap:10}}>
        <span className="pill good">BUY: {buys.length}</span>
        <span className="pill bad">SELL: {sells.length}</span>
        <span className="pill warn">HOLD: {holds.length}</span>
        <span className="muted">Eligible signals: {data?.scanned ?? 0}</span>
        <span className="muted">Universe: {data?.universe_count ?? 50} stocks</span>
        <span className="muted">Fresh data: {data?.data_available ?? 0}/{data?.universe_count ?? 50}</span>
      </div>
      {loading && <p className="muted">Refreshing historical market data in small batches. The first scan may take a little time.</p>}
      {!data?.provider_connected && <p className="muted">{data?.message || 'Connect your market-data provider to generate suggestions.'}</p>}
      {error && <p className="muted">{error}</p>}
      {data?.provider_connected && (
        <p className="muted">
          Kite CLI history refresh: {data.history_refresh_success ?? 0}/{data.history_refresh_attempted ?? 50} stocks returned candles.
          {data.cache_hit ? ' Showing cached scan results.' : ' Scan completed.'}
        </p>
      )}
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
      ) : data?.provider_connected && <p className="empty">No eligible fresh candles were available for scoring. Check the refresh results above; the scanner will not use demo or stale prices.</p>}
      <p className="muted" style={{marginTop:12}}>
        {data?.method || 'Rule-based technical scoring.'} {data?.universe_note || ''}
        {' '}Suggestions are research signals, not guaranteed predictions. Review liquidity, news, risk and price action before acting.
      </p>
      <p className="muted">Paper trading ON · Live execution OFF. This tab does not place orders.</p>
    </section>
  );
}
