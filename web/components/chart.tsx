"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { useAppState } from "./app-state";

const ReactECharts = dynamic(() => import("echarts-for-react"), { ssr: false, loading: () => <div className="h-full" /> });

export interface ChartTheme {
  fg: string;
  muted: string;
  border: string;
  card: string;
  /** A raised neutral surface: the low end of sequential scales. */
  raised: string;
  /** The lead colour: one thing per chart. */
  accent: string;
  sans: string;
  series: string[];
  success: string;
  warning: string;
  danger: string;
}

function readTheme(): ChartTheme {
  const s = getComputedStyle(document.documentElement);
  const v = (n: string) => s.getPropertyValue(n).trim();
  return {
    fg: v("--foreground"),
    muted: v("--muted-foreground"),
    border: v("--border"),
    card: v("--popover"),
    raised: v("--elevated"),
    accent: v("--chart-1"),
    sans: getComputedStyle(document.body).fontFamily,
    series: [v("--chart-1"), v("--chart-2"), v("--chart-3"), v("--chart-4"), v("--chart-5"), "#a99a7a", "#7aa8a3", "#b58fa0", "#9aa06a"],
    success: v("--success"),
    warning: v("--warning"),
    danger: v("--destructive"),
  };
}

export function useChartTheme(): ChartTheme | null {
  const { theme } = useAppState();
  const [t, setT] = useState<ChartTheme | null>(null);
  useEffect(() => {
    const id = requestAnimationFrame(() => setT(readTheme()));
    return () => cancelAnimationFrame(id);
  }, [theme]);
  return t;
}

/** Base options every chart shares: fonts, axis colors, tooltip styling. */
export function base(t: ChartTheme) {
  const axis = {
    axisLine: { lineStyle: { color: t.border } },
    axisTick: { show: false },
    axisLabel: { color: t.muted, fontSize: 11 },
    splitLine: { lineStyle: { color: t.border } },
    nameTextStyle: { color: t.muted, fontSize: 11 },
  };
  return {
    color: t.series,
    textStyle: { fontFamily: t.sans, color: t.fg },
    grid: { left: 8, right: 16, top: 24, bottom: 8, containLabel: true },
    tooltip: {
      backgroundColor: t.card,
      borderColor: t.border,
      textStyle: { color: t.fg, fontSize: 12 },
      extraCssText: "border-radius:8px;box-shadow:0 8px 24px rgba(0,0,0,.18);",
    },
    legendStyle: { show: true, textStyle: { color: t.muted, fontSize: 12 }, icon: "circle", itemWidth: 8, itemHeight: 8, itemGap: 16 },
    xAxis: axis,
    yAxis: axis,
    animationDuration: 400,
    animationEasing: "cubicOut",
  };
}

export function Chart({ option, height = 260, ariaLabel, fill }: { option: object | null; height?: number; ariaLabel: string; fill?: boolean }) {
  if (fill)
    return (
      <div style={{ "--h": `${height}px` } as React.CSSProperties} className="h-(--h) fit:h-full fit:min-h-40" role="img" aria-label={ariaLabel}>
        {option && <ReactECharts option={option} style={{ height: "100%", width: "100%" }} notMerge lazyUpdate />}
      </div>
    );
  return (
    <div style={{ height }} role="img" aria-label={ariaLabel}>
      {option && <ReactECharts option={option} style={{ height: "100%", width: "100%" }} notMerge lazyUpdate />}
    </div>
  );
}
