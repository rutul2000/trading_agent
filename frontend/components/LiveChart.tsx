'use client';

import { useEffect, useRef, useState } from 'react';
import {
  createChart,
  CandlestickSeries,
  LineSeries,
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
};

export default function LiveChart({ symbol, timeframe, initialCandles, onCandleUpdate }: Props) {
  const el = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<any>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const [connected, setConnected] = useState(false);

  // Create chart
  useEffect(() => {
    if (!el.current) return;

    const chart = createChart(el.current, {
      height: 500,
      layout: {
        background: { color: '#0b1220' },
        textColor: '#cbd5e1',
      },
      grid: {
        vertLines: { color: '#1e293b' },
        horzLines: { color: '#1e293b' },
      },
      rightPriceScale: { borderColor: '#334155' },
      timeScale: {
        borderColor: '#334155',
        timeVisible: true,
        secondsVisible: timeframe === '1minute',
      },
      crosshair: { mode: 0 },
    });

    const series = chart.addSeries(CandlestickSeries, {
      upColor: '#22c55e',
      downColor: '#ef4444',
      borderUpColor: '#22c55e',
      borderDownColor: '#ef4444',
      wickUpColor: '#22c55e',
      wickDownColor: '#ef4444',
    });

    series.setData(
      initialCandles.map(c => ({
        time: c.time as UTCTimestamp,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      }))
    );

    chart.timeScale().fitContent();

    chartRef.current = chart;
    seriesRef.current = series;

    const resize = () => {
      chart.applyOptions({ width: el.current?.clientWidth || 800 });
    };
    window.addEventListener('resize', resize);
    resize();

    return () => {
      window.removeEventListener('resize', resize);
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, []);

  // WebSocket connection for live updates
  useEffect(() => {
    const API = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';
    const wsUrl = API.replace('http', 'ws') + `/api/data/ws?symbol=${symbol}`;

    const connect = () => {
      wsRef.current = new WebSocket(wsUrl);
      
      wsRef.current.onopen = () => {
        setConnected(true);
        console.log(`WS connected for ${symbol}`);
        // Subscribe to symbol
        wsRef.current?.send(JSON.stringify({ action: 'subscribe', symbols: [symbol] }));
      };

      wsRef.current.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'tick') {
            // Handle tick - would need to aggregate into candles
            console.log('Tick:', msg.data);
          }
        } catch (e) {
          console.error('WS message error:', e);
        }
      };

      wsRef.current.onclose = () => {
        setConnected(false);
        // Reconnect after 5 seconds
        setTimeout(connect, 5000);
      };

      wsRef.current.onerror = (err) => {
        console.error('WS error:', err);
      };
    };

    connect();

    return () => {
      wsRef.current?.close();
    };
  }, [symbol, timeframe]);

  // Update candle data
  useEffect(() => {
    if (!seriesRef.current || !initialCandles.length) return;
    
    seriesRef.current.setData(
      initialCandles.map(c => ({
        time: c.time as UTCTimestamp,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      }))
    );
    chartRef.current?.timeScale().fitContent();
  }, [initialCandles]);

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <span style={{ fontSize: 14, fontWeight: 500 }}>{symbol} · {timeframe}</span>
        <span style={{ 
          display: 'flex', 
          alignItems: 'center', 
          gap: 6, 
          fontSize: 12,
          color: connected ? '#22c55e' : '#ef4444'
        }}>
          <span style={{
            width: 8, height: 8, borderRadius: '50%',
            background: connected ? '#22c55e' : '#ef4444'
          }} />
          {connected ? 'LIVE' : 'RECONNECTING'}
        </span>
      </div>
      <div
        ref={el}
        style={{ width: '100%', minHeight: 500 }}
      />
    </div>
  );
}