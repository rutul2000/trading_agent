'use client';

import { useEffect, useRef, useState } from 'react';
import {
  createChart,
  CandlestickSeries,
  type IChartApi,
  type UTCTimestamp,
} from 'lightweight-charts';

export type LiveCandle = {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

type Props = {
  symbol: string;
  timeframe: string;
  initialCandles: LiveCandle[];
  onCandleUpdate?: (candle: LiveCandle) => void;
  wsPath?: string;
};

const timeframeSeconds: Record<string, number> = {
  '1minute': 60, '3minute': 180, '5minute': 300, '10minute': 600,
  '15minute': 900, '30minute': 1800, '60minute': 3600, day: 86400,
};

export default function LiveChart({ symbol, timeframe, initialCandles, onCandleUpdate, wsPath }: Props) {
  const el = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<any>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const lastCandleRef = useRef<LiveCandle | null>(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!el.current) return;
    const chart = createChart(el.current, {
      height: 420,
      layout: { background: { color: '#0b1220' }, textColor: '#cbd5e1' },
      grid: { vertLines: { color: '#1e293b' }, horzLines: { color: '#1e293b' } },
      rightPriceScale: { borderColor: '#334155' },
      timeScale: { borderColor: '#334155', timeVisible: true, secondsVisible: timeframe === '1minute' },
      crosshair: { mode: 0 },
    });
    const series = chart.addSeries(CandlestickSeries, {
      upColor: '#22c55e', downColor: '#ef4444',
      borderUpColor: '#22c55e', borderDownColor: '#ef4444',
      wickUpColor: '#22c55e', wickDownColor: '#ef4444',
    });
    chartRef.current = chart;
    seriesRef.current = series;
    const resize = () => chart.applyOptions({ width: el.current?.clientWidth || 800 });
    window.addEventListener('resize', resize);
    resize();
    return () => {
      window.removeEventListener('resize', resize);
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, [timeframe]);

  useEffect(() => {
    if (!seriesRef.current) return;
    const ordered = [...initialCandles].sort((a, b) => a.time - b.time);
    seriesRef.current.setData(ordered.map(c => ({
      time: c.time as UTCTimestamp, open: c.open, high: c.high, low: c.low, close: c.close,
    })));
    lastCandleRef.current = ordered.length ? { ...ordered[ordered.length - 1] } : null;
    chartRef.current?.timeScale().fitContent();
  }, [initialCandles]);

  useEffect(() => {
    let stopped = false;
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
    const API = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';
    const wsUrl = API.replace(/^http/, 'ws') + (wsPath || ('/api/data/ws?symbol=' + encodeURIComponent(symbol)));

    const connect = () => {
      if (stopped) return;
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;
      ws.onopen = () => {
        if (stopped) return;
        setConnected(true);
        ws.send(JSON.stringify({ action: 'subscribe', symbols: [symbol] }));
      };
      ws.onmessage = event => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type !== 'tick' || msg.data?.symbol !== symbol) return;
          const price = Number(msg.data.price);
          const rawTime = Date.parse(msg.data.timestamp);
          if (!Number.isFinite(price) || price <= 0 || !Number.isFinite(rawTime)) return;
          const seconds = timeframeSeconds[timeframe] || 300;
          const bucket = Math.floor(Math.floor(rawTime / 1000) / seconds) * seconds;
          const previous = lastCandleRef.current;
          let next: LiveCandle;
          if (!previous || bucket > previous.time) {
            next = { time: bucket, open: previous?.close ?? price, high: price, low: price, close: price, volume: 0 };
          } else if (bucket === previous.time) {
            next = { ...previous, high: Math.max(previous.high, price), low: Math.min(previous.low, price), close: price };
          } else {
            return; // Ignore delayed ticks that would move the chart backwards.
          }
          lastCandleRef.current = next;
          seriesRef.current?.update({
            time: next.time as UTCTimestamp, open: next.open, high: next.high, low: next.low, close: next.close,
          });
          onCandleUpdate?.(next);
        } catch (error) {
          console.error('Live tick parsing error:', error);
        }
      };
      ws.onclose = () => {
        setConnected(false);
        if (!stopped) reconnectTimer = setTimeout(connect, 3000);
      };
      ws.onerror = () => ws.close();
    };

    connect();
    return () => {
      stopped = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      wsRef.current?.close();
      wsRef.current = null;
      setConnected(false);
    };
  }, [symbol, timeframe, onCandleUpdate, wsPath]);

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <span style={{ fontSize: 14, fontWeight: 500 }}>{symbol} · {timeframe}</span>
        <span style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: connected ? '#22c55e' : '#ef4444' }}>
          <span style={{ width: 8, height: 8, borderRadius: '50%', background: connected ? '#22c55e' : '#ef4444' }} />
          {connected ? 'LIVE TICKS' : 'RECONNECTING'}
        </span>
      </div>
      <div ref={el} style={{ width: '100%', minHeight: 420 }} />
    </div>
  );
}
