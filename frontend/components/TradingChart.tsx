
'use client';

import { useEffect, useRef } from 'react';

import {
  createChart,
  CandlestickSeries,
  LineSeries,
  type IChartApi,
  type UTCTimestamp,
} from 'lightweight-charts';

export type Candle = {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export type Trendline = {
  id: number;
  name: string;
  symbol: string;
  timeframe: string;
  t1: number;
  p1: number;
  t2: number;
  p2: number;
  crossing: string;
  action: string;
  trigger_mode: string;
  confirmation: string;
  enabled: boolean | number;
};

type DrawPoint = {
  time: number;
  price: number;
};

type Props = {
  candles: Candle[];
  lines: Trendline[];
  drawing: boolean;
  onDraw: (a: DrawPoint, b: DrawPoint) => void;
};

export default function TradingChart({
  candles,
  lines,
  drawing,
  onDraw,
}: Props) {
  const el = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<any>(null);

  const first = useRef<DrawPoint | null>(null);
  const drawRef = useRef(onDraw);
  const drawingRef = useRef(drawing);

  drawRef.current = onDraw;
  drawingRef.current = drawing;

  // Create chart
  useEffect(() => {
    if (!el.current) return;

    const chart = createChart(el.current, {
      height: 470,
      layout: {
        background: { color: '#0b1220' },
        textColor: '#cbd5e1',
      },
      grid: {
        vertLines: { color: '#1e293b' },
        horzLines: { color: '#1e293b' },
      },
      rightPriceScale: {
        borderColor: '#334155',
      },
      timeScale: {
        borderColor: '#334155',
        timeVisible: true,
        secondsVisible: false,
      },
      crosshair: {
        mode: 0,
      },
    });

    const series = chart.addSeries(CandlestickSeries, {
      upColor: '#22c55e',
      downColor: '#ef4444',
      borderUpColor: '#22c55e',
      borderDownColor: '#ef4444',
      wickUpColor: '#22c55e',
      wickDownColor: '#ef4444',
    });

    chartRef.current = chart;
    candleRef.current = series;

    const resize = () => {
      chart.applyOptions({
        width: el.current?.clientWidth || 800,
      });
    };

    window.addEventListener('resize', resize);
    resize();

    // Handle two-click trendline drawing
    chart.subscribeClick((param) => {
      if (
        !drawingRef.current ||
        !param.point ||
        !param.time
      ) {
        return;
      }

      const price = series.coordinateToPrice(param.point.y);

      if (price === null) return;

      const point: DrawPoint = {
        time: Number(param.time),
        price: Number(price),
      };

      if (!first.current) {
        first.current = point;
      } else {
        // Prevent anchors at the same timestamp
        if (first.current.time === point.time) {
          first.current = point;
          return;
        }

        drawRef.current(first.current, point);
        first.current = null;
      }
    });

    return () => {
      window.removeEventListener('resize', resize);
      chart.remove();
      chartRef.current = null;
      candleRef.current = null;
    };
  }, []);

  // Reset first anchor when drawing mode is disabled
  useEffect(() => {
    drawingRef.current = drawing;

    if (!drawing) {
      first.current = null;
    }
  }, [drawing]);

  // Update candlestick data
  useEffect(() => {
    if (!candleRef.current || !candles.length) return;

    candleRef.current.setData(
      candles.map((c) => ({
        time: c.time as UTCTimestamp,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      }))
    );

    chartRef.current?.timeScale().fitContent();
  }, [candles]);

  // Render trendlines
  useEffect(() => {
    const chart = chartRef.current;

    if (!chart) return;

    const existing = (chart as any).__trendSeries as any[] | undefined;

    existing?.forEach((series) => {
      try {
        chart.removeSeries(series);
      } catch {
        // Series may already have been removed
      }
    });

    const next: any[] = [];

    const end = candles[candles.length - 1]?.time;

    if (end === undefined) {
      (chart as any).__trendSeries = next;
      return;
    }

    for (const l of lines) {
      if (!l.enabled) continue;

      // Skip invalid trendlines with identical timestamps
      if (l.t1 === l.t2) continue;

      // Calculate trendline slope
      const slope = (l.p2 - l.p1) / (l.t2 - l.t1);

      // Calculate trendline price at latest candle
      const endPrice = l.p1 + slope * (end - l.t1);

      const series = chart.addSeries(LineSeries, {
        color: l.action === 'BUY' ? '#38bdf8' : '#f59e0b',
        lineWidth: 2,
        lineStyle: 2,
        priceLineVisible: false,
        lastValueVisible: false,
      });

      const points = [
        {
          time: l.t1 as UTCTimestamp,
          value: l.p1,
        },
        {
          time: l.t2 as UTCTimestamp,
          value: l.p2,
        },
        {
          time: end as UTCTimestamp,
          value: endPrice,
        },
      ].sort((a, b) => Number(a.time) - Number(b.time));

      series.setData(points);

      next.push(series);
    }

    (chart as any).__trendSeries = next;
  }, [lines, candles]);

  return (
    <div>
      <div
        ref={el}
        style={{
          width: '100%',
          minHeight: 470,
        }}
      />

      <div className="chart-hint">
        {drawing
          ? 'Drawing mode: click two different candle positions on the chart to create a trendline.'
          : 'Select "Draw trendline" to place two anchors.'}
      </div>
    </div>
  );
}
