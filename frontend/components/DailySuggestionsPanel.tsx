'use client';

import { useCallback, useEffect, useState } from 'react';
const API = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';
type Suggestion = { symbol: string; action: 'BUY'|'SELL'|'HOLD'; score: number; confidence: number; price: number; rsi: number; relative_volume: number; stop_loss_reference: number; target_reference: number; reasons: string[]; candle_time: number; };
type Result = { provider_connected: boolean; timeframe: string; universe_count?: number; scanned: number; processed?: number; progress_percent?: number; scan_complete?: boolean; data_available?: number; history_refresh_success?: number; history_refresh_attempted?: number; buy_count?: number; sell_count?: number; hold_count?: number; suggestions: Suggestion[]; message?: string; universe_note?: string; method?: string; paper_trading: boolean; live_execution_enabled: boolean; };
export default function DailySuggestionsPanel() {
  const [timeframe,setTimeframe]=useState('5minute'), [data,setData]=useState<Result|null>(null);
  const [loading,setLoading]=useState(false), [error,setError]=useState('');
  const load=useCallback(async(force=false)=>{setLoading(true);setError('');try{
    const q=new URLSearchParams({timeframe,refresh:force?'true':'false'});
    const r=await fetch(API+'/api/analysis/daily-suggestions?'+q,{cache:'no-store'});
    if(!r.ok)throw new Error(await r.text());setData(await r.json());
  }catch(e:any){setError(e.message||'Scan failed');}finally{setLoading(false);}},[timeframe]);
  useEffect(()=>{let stopped=false;let timer:number|undefined;
    const run=async()=>{await load(false);if(!stopped)timer=window.setTimeout(run, data?.scan_complete?120000:2500);};
    run();return()=>{stopped=true;if(timer)window.clearTimeout(timer);};
  },[load,data?.scan_complete]);
  const rows=data?.suggestions||[];
  const [filter,setFilter]=useState('ALL'),[search,setSearch]=useState(''),[page,setPage]=useState(1);
  const filtered=rows.filter(x=>(filter==='ALL'||x.action===filter)&&x.symbol.toLowerCase().includes(search.toLowerCase()));
  const pageSize=25, pages=Math.max(1,Math.ceil(filtered.length/pageSize));
  const shown=filtered.slice((page-1)*pageSize,page*pageSize);
  return <section className="panel" style={{margin:'0 24px 20px'}}>
    <div className="panel-head"><div><h2>All NSE Stocks · Market Scanner</h2><p>Official NSE EQ-series universe; history is refreshed in small read-only Kite CLI batches.</p></div>
      <div className="actions"><select value={timeframe} onChange={e=>{setPage(1);setTimeframe(e.target.value);}}><option value="5minute">Intraday · 5 min</option><option value="15minute">Intraday · 15 min</option><option value="day">Daily · Swing</option></select><button className="secondary" disabled={loading} onClick={()=>load(true)}>Restart full scan</button></div></div>
    <div className="list-row" style={{flexWrap:'wrap',gap:12}}>
      <span className="pill good">BUY: {data?.buy_count??0}</span><span className="pill bad">SELL: {data?.sell_count??0}</span><span className="pill warn">HOLD: {data?.hold_count??0}</span>
      <span className="muted">Universe: {data?.universe_count??'—'}</span><span className="muted">Processed: {data?.processed??0}/{data?.universe_count??'—'}</span><span className="muted">Fresh: {data?.data_available??0}</span>
    </div>
    <div style={{height:7,background:'var(--border)',borderRadius:8,overflow:'hidden',marginTop:12}}><div style={{height:'100%',width:(data?.progress_percent??0)+'%',background:'var(--accent,#38bdf8)',transition:'width .2s'}}/></div>
    <p className="muted">{loading?'Refreshing the next batch… ':''}{data?.progress_percent??0}% complete · {data?.history_refresh_success??0}/{data?.history_refresh_attempted??0} symbols returned candles.{data?.scan_complete?' Full universe scan complete.':' Scan continues automatically in batches.'}</p>
    {error&&<p className="muted">{error}</p>}{data&&!data.provider_connected&&<p className="muted">{data.message}</p>}
    <div className="list-row" style={{gap:8,flexWrap:'wrap',marginTop:12}}><input value={search} onChange={e=>{setSearch(e.target.value);setPage(1);}} placeholder="Filter symbol…" /><select value={filter} onChange={e=>{setFilter(e.target.value);setPage(1);}}><option value="ALL">All signals</option><option value="BUY">BUY</option><option value="SELL">SELL</option><option value="HOLD">HOLD</option></select></div>
    <div className="table-wrap" style={{marginTop:12}}><table><thead><tr><th>Stock</th><th>Signal</th><th>Score</th><th>Confidence</th><th>LTP*</th><th>RSI</th><th>Rel. volume</th><th>Stop ref.</th><th>Target ref.</th><th>Reason</th></tr></thead><tbody>
      {shown.map(x=><tr key={x.symbol}><td><b>{x.symbol}</b><small>{new Date(x.candle_time*1000).toLocaleTimeString()}</small></td><td><span className={'pill '+(x.action==='BUY'?'good':x.action==='SELL'?'bad':'warn')}>{x.action}</span></td><td>{x.score}</td><td>{Math.round(x.confidence*100)}%</td><td>{x.price.toFixed(2)}</td><td>{x.rsi.toFixed(1)}</td><td>{x.relative_volume.toFixed(2)}x</td><td>{x.stop_loss_reference.toFixed(2)}</td><td>{x.target_reference.toFixed(2)}</td><td><small>{x.reasons.join(' · ')}</small></td></tr>)}
    </tbody></table></div>
    <div className="list-row" style={{justifyContent:'space-between',marginTop:10}}><small className="muted">Showing {shown.length} of {filtered.length} scored stocks · Page {page}/{pages}</small><div className="actions"><button className="secondary" disabled={page<=1} onClick={()=>setPage(p=>p-1)}>Previous</button><button className="secondary" disabled={page>=pages} onClick={()=>setPage(p=>p+1)}>Next</button></div></div>
    <p className="muted">*Price is the latest eligible historical candle close, not a guaranteed real-time quote. {data?.method||''} {data?.universe_note||''}</p>
    <p className="muted">Paper trading ON · Live execution OFF. Scanner does not place orders.</p>
  </section>;
}
