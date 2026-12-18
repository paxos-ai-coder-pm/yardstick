"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ArrowRight, SlidersHorizontal, X } from "lucide-react";
import { useAppState } from "@/components/app-state";
import { base, Chart, useChartTheme, type ChartTheme } from "@/components/chart";
import { Empty, ErrorNote, Loading, NativeSelect, PageHeader, Panel, Pill, SimulatedBadge, SourceBadge, StatusPill, inputCls } from "@/components/ui-bits";
import { ARCH_NAMES, ciPct, date, label, num, pct, secs, usd } from "@/lib/format";
import { useApi, useSourceState } from "@/lib/use-api";
import type { CI } from "@/lib/api";
import { cn } from "@/lib/utils";

type Dash = any;

const NO_FILTERS: Record<string, string> = {};

const TABS = [
  { id: "overview", label: "Overview" },
  { id: "quality", label: "Cost & quality" },
  { id: "agents", label: "Agents & runs" },
  { id: "failures", label: "Failures" },
  { id: "spend", label: "Spend" },
] as const;
type Tab = (typeof TABS)[number]["id"];

export default function DashboardPage() {
  const { source } = useAppState();
  const [filters, setFilters] = useSourceState<Record<string, string>>(source, NO_FILTERS);
  const qs = useMemo(() => {
    const p = new URLSearchParams({ source });
    for (const [k, v] of Object.entries(filters)) if (v) p.set(k, v);
    return p.toString();
  }, [source, filters]);
  const { data, error, loading } = useApi<Dash>(`/api/dashboard?${qs}`);
  const opts = useApi<any>(`/api/dashboard/filters?source=${source}`).data;
  const t = useChartTheme();
  const active = Object.values(filters).filter(Boolean).length;
  const set = (k: string) => (v: string) => setFilters({ ...filters, [k]: v });
  const [tab, setTab] = useState<Tab>("overview");
  const [showFilters, setShowFilters] = useState(false);

  return (
    // On screens that fit, the page is exactly one viewport tall (main has 2rem of padding top and bottom).
    <div className="fit:flex fit:h-[calc(100dvh-4rem)] fit:flex-col">
      <PageHeader
        title="Dashboard"
        description="What your AI systems deliver, what each success costs, and where they fail."
        showSource
      />
      {source === "imported" && (
        <div className="mb-4 flex shrink-0 items-center gap-2 rounded-lg border bg-card px-3 py-2 text-sm">
          <SourceBadge system="lolo" /><SourceBadge system="9to5" />
          <span className="text-muted-foreground">
            Runs imported read-only from LoLo and 9to5. They run on a Claude subscription, so cost is <b className="text-foreground">not metered</b>. Import or refresh them in <Link href="/integrations" className="text-primary hover:underline">Integrations</Link>.
          </span>
        </div>
      )}

      <div className="mb-4 flex shrink-0 flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-lg border bg-card p-0.5 text-sm" role="tablist" aria-label="Dashboard sections">
          {TABS.map((x) => (
            <button
              key={x.id}
              role="tab"
              aria-selected={tab === x.id}
              onClick={() => setTab(x.id)}
              className={cn(
                "rounded-md px-3 py-1 transition-colors duration-150",
                tab === x.id ? "bg-secondary text-foreground" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {x.label}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          {source === "demo" && (
            <span className="mr-2 inline-flex items-center gap-2 text-sm text-muted-foreground">
              <SimulatedBadge />
              Synthetic demo data. Switch to <b className="font-medium text-foreground">Live data</b> for measured results
            </span>
          )}
          {active > 0 && (
            <button onClick={() => setFilters({})} className="inline-flex h-8 items-center gap-1 rounded-md px-2 text-xs text-muted-foreground transition-colors hover:text-foreground">
              <X className="size-3.5" /> Clear {active}
            </button>
          )}
          <button
            onClick={() => setShowFilters(!showFilters)}
            aria-expanded={showFilters}
            aria-controls="dashboard-filters"
            className={cn(
              "inline-flex h-8 items-center gap-1.5 rounded-md border px-3 text-sm transition-colors",
              showFilters ? "bg-secondary text-foreground" : "bg-card text-muted-foreground hover:text-foreground",
            )}
          >
            <SlidersHorizontal className="size-4" /> Filters
            {active > 0 && <span className="font-mono text-xs text-primary tabular">{active}</span>}
          </button>
        </div>
      </div>

      <div id="dashboard-filters" hidden={!showFilters} className="mb-4 shrink-0 flex-wrap items-end gap-3 rounded-xl border bg-card p-4 [&:not([hidden])]:flex">
        <FilterDate label="From" value={filters.date_from} onChange={set("date_from")} />
        <FilterDate label="To" value={filters.date_to} onChange={set("date_to")} />
        <FilterSel label="Provider" value={filters.provider} options={opts?.providers} onChange={set("provider")} />
        <FilterSel label="Model" value={filters.model} options={opts?.models} onChange={set("model")} />
        <FilterSel label="Agents" value={filters.architecture} options={opts?.architectures} fmt={(a) => ARCH_NAMES[a] ?? a} onChange={set("architecture")} />
        <FilterSel label="Experiment" value={filters.experiment_id} options={opts?.experiments?.map((e: any) => String(e.id))} fmt={(id) => opts?.experiments?.find((e: any) => String(e.id) === id)?.name ?? id} onChange={set("experiment_id")} />
        <FilterSel label="Category" value={filters.category} options={opts?.categories} fmt={label} onChange={set("category")} />
        <FilterSel label="Difficulty" value={filters.difficulty} options={opts?.difficulties} fmt={label} onChange={set("difficulty")} />
        <FilterSel label="Status" value={filters.status} options={opts?.statuses} fmt={label} onChange={set("status")} />
      </div>

      <ErrorNote error={error} />
      {loading && !data && <Loading label="Loading the dashboard" />}
      {data && data.kpis.attempted === 0 ? (
        source === "imported" && !active ? (
          <Empty title="Nothing imported yet" action={<Link href="/integrations" className="inline-flex h-8 items-center gap-1 rounded-md bg-primary px-3 text-sm text-primary-foreground">Import LoLo and 9to5 runs <ArrowRight className="size-3.5" /></Link>}>
            Bring in LoLo&apos;s experiments and 9to5&apos;s jobs to see them here, labeled by source.
          </Empty>
        ) : source === "live" ? (
          <Empty
            title={active ? "No live runs match these filters" : "No live experiments yet"}
            action={!active && <Link href="/experiments/new" className="inline-flex h-8 items-center gap-1 rounded-md bg-primary px-3 text-sm text-primary-foreground">Build your first experiment <ArrowRight className="size-3.5" /></Link>}
          >
            {active ? "Clear a filter or two." : "Run an experiment and its measured results will show up here. Until then, the demo data shows what the dashboard looks like."}
          </Empty>
        ) : (
          <Empty title="No runs match these filters">Clear a filter or two.</Empty>
        )
      ) : data && t ? (
        <div className="fit:min-h-0 fit:flex-1" role="tabpanel" aria-label={TABS.find((x) => x.id === tab)?.label}>
          <DashboardBody d={data} t={t} source={source} tab={tab} />
        </div>
      ) : null}
    </div>
  );
}

function FilterDate({ label: l, value, onChange }: { label: string; value?: string; onChange: (v: string) => void }) {
  return (
    <label className="flex flex-col gap-0.5 text-xs text-muted-foreground">
      {l}
      <input type="date" value={value ?? ""} onChange={(e) => onChange(e.target.value)} className={cn(inputCls, "w-36")} />
    </label>
  );
}

function FilterSel({ label: l, value, options, onChange, fmt = (x) => x }: { label: string; value?: string; options?: string[]; onChange: (v: string) => void; fmt?: (v: string) => string }) {
  return (
    <label className="flex flex-col gap-0.5 text-xs text-muted-foreground">
      {l}
      <NativeSelect value={value ?? ""} onChange={(e) => onChange(e.target.value)} className="w-40">
        <option value="">All</option>
        {options?.map((o) => <option key={o} value={o}>{fmt(o)}</option>)}
      </NativeSelect>
    </label>
  );
}

function Kpi({ title, value, sub, hint }: { title: string; value: string; sub?: React.ReactNode; hint: string }) {
  return (
    <div className="rounded-xl border bg-card p-5" title={hint}>
      <div className="text-sm text-muted-foreground">{title}</div>
      <div className="tabular mt-3 font-mono text-[28px] font-medium leading-none">{value}</div>
      {sub && <div className="mt-3 text-xs text-muted-foreground">{sub}</div>}
    </div>
  );
}

function ciText(ci: CI) {
  const c = ciPct(ci);
  return c ? `95% CI ${c}` : "Too few runs for an interval";
}

function DashboardBody({ d, t, source, tab }: { d: Dash; t: ChartTheme; source: string; tab: Tab }) {
  const k = d.kpis;
  const sim = source === "demo";
  const sub = k.cost_basis === "subscription";
  const costNote = sub ? (k.reported_cost_usd ? `Not metered. The tools printed ${usd(k.reported_cost_usd, 2)} at list price, not billed.` : "Not metered")
    : !k.cost_complete ? "Some runs have no price" : sim ? "Simulated prices" : k.cost_verified ? "From verified prices" : "Includes unverified prices";
  // Two equal rows that share the tab's height on fitting screens; a plain stack elsewhere.
  const grid2 = "grid gap-4 lg:grid-cols-2 fit:h-full fit:grid-rows-2";

  if (tab === "quality")
    return (
      <div className={grid2}>
        <Panel title="Performance over time" subtitle="Weekly success rate, quality and spend" fill="chart">
          <Chart fill ariaLabel="Line chart of weekly success rate and spend" option={history(d, t)} height={280} />
        </Panel>
        <Panel title="Quality vs latency" subtitle="Median latency against quality, per configuration" fill="chart">
          <Chart fill ariaLabel="Scatter of quality against median latency" option={qualityLatency(d, t)} height={260} />
        </Panel>
        <Panel title="Pareto efficiency frontier" subtitle="Configurations no other beats on both cost and quality" fill="list">
          <ParetoList points={d.cost_quality} />
        </Panel>
        <Panel title="Success rate heatmap" subtitle="Model × task category" fill="chart">
          <Chart fill ariaLabel="Heatmap of success rate by model and category" option={heatmap(d, t)} height={Math.max(220, new Set(d.heatmap.map((h: any) => h.model)).size * 44 + 90)} />
        </Panel>
      </div>
    );

  if (tab === "agents")
    return (
      <div className={grid2}>
        <Panel title="Agent architecture comparison" subtitle="Does adding agents pay off?" fill="chart">
          <Chart fill ariaLabel="Bar chart comparing architectures" option={architectures(d, t)} height={260} />
        </Panel>
        <LiveActivity source={source} />
        <Panel title="Latency distribution" subtitle="End-to-end run time" fill="chart">
          <Chart fill ariaLabel="Histogram of run latency" option={latency(d, t)} height={240} />
        </Panel>
        <Panel title="Recent experiments" actions={<Link href="/experiments" className="text-xs text-primary hover:underline">All experiments</Link>} fill="list">
            <ul className="divide-y">
              {d.recent_experiments.map((e: any) => (
                <li key={e.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                  <Link href={`/experiments/${e.id}`} className="min-w-0 truncate transition-colors hover:text-primary">{e.name}</Link>
                  <div className="flex shrink-0 items-center gap-2 text-xs text-muted-foreground">
                    {e.arms} arms · {date(e.created_at)} <StatusPill status={e.status} />
                  </div>
                </li>
              ))}
            </ul>
          </Panel>
      </div>
    );

  if (tab === "failures")
    return (
      <div className="grid gap-4 lg:grid-cols-2 fit:h-full fit:grid-rows-1">
        <Panel title="Failure distribution" subtitle="Why runs failed" fill="chart">
          {d.failures.length ? <Chart fill ariaLabel="Bar chart of failure types" option={failures(d, t)} height={Math.max(180, d.failures.length * 26)} /> : <Empty title="No failures recorded" />}
        </Panel>
        <Panel title="Optimization recommendations" subtitle={sim ? "Simulated examples" : "From experiment evidence"} fill="list">
          <Recommendations recs={d.recommendations} sim={sim} />
        </Panel>
      </div>
    );

  if (tab === "spend")
    return (
      <div className={grid2}>
        <Panel title="Monthly spend and forecast" subtitle="The forecast is a straight-line projection, not a commitment" info="Linear fit over the months shown." fill="chart">
          <Chart fill ariaLabel="Monthly spend with projected months" option={forecast(d, t)} height={240} />
        </Panel>
        <Panel title="Cost by agent" subtitle="Where spend goes inside multi-agent runs" fill="chart">
          <Chart fill ariaLabel="Bars of cost by agent role" option={agents(d, t)} height={Math.max(220, d.agents.length * 24)} />
        </Panel>
        <Panel title="Token consumption" subtitle="Input and output tokens by model" fill="chart" className="lg:col-span-2">
          <Chart fill ariaLabel="Stacked bars of tokens by model" option={tokens(d, t)} height={240} />
        </Panel>
      </div>
    );

  return (
    <div className="flex flex-col gap-4 fit:h-full">
      <div className="grid shrink-0 grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Kpi title="Total AI expenditure" value={sub ? "Subscription" : usd(k.total_cost_usd, 2)} sub={costNote} hint="Sum of API costs across the runs shown." />
        <Kpi title="Task success rate" value={pct(k.success_rate)} sub={ciText(k.success_rate_ci)} hint="Successful tasks / attempted tasks. Excludes runs graded by a low-confidence judge." />
        <Kpi title="Cost per successful task" value={sub ? "Not metered" : usd(k.cost_per_success)} sub={`${num(k.successes)} successes from ${num(k.attempted)} attempts`} hint="Total cost / successful tasks." />
        <Kpi
          title="Potential cost savings"
          value={k.estimated_savings?.pct != null ? pct(k.estimated_savings.pct / 100, 0) : "—"}
          sub={k.estimated_savings ? <>{usd(k.estimated_savings.per_success_usd)} per success · <span className="text-warning">estimate</span></> : "Needs paid runs to compare"}
          hint={k.estimated_savings?.basis ?? "Compares the median arm's cost per success with the cheapest arm of at least median quality."}
        />
      </div>

      <div className="shrink-0">
        <div className="grid grid-cols-2 gap-x-6 gap-y-4 rounded-xl border bg-card px-5 py-3 sm:grid-cols-4 lg:grid-cols-8">
          <MiniStat l="Experiments" v={num(k.experiments)} />
          <MiniStat l="Tasks executed" v={num(k.tasks_executed)} />
          <MiniStat l="Failed tasks" v={num(k.failed_tasks)} />
          <MiniStat l="Avg quality" v={k.quality == null ? "—" : (k.quality * 100).toFixed(0) + "/100"} />
          <MiniStat l="P50 / P95 latency" v={`${secs(k.latency_p50_ms)} / ${secs(k.latency_p95_ms)}`} />
          <MiniStat l="P99 latency" v={secs(k.latency_p99_ms)} />
          <MiniStat l="Tokens" v={num(k.input_tokens + k.output_tokens)} />
          <MiniStat l="Agent reliability" v={pct(k.agent_reliability)} title="Share of agent steps that completed without an error." />
        </div>
        {k.low_confidence_runs > 0 && (
          <p className="mt-2 text-xs text-muted-foreground">
            {num(k.low_confidence_runs)} runs graded by a local or self-judging model are left out of the success and quality figures.
          </p>
        )}
      </div>

      {/* The lead chart takes three fifths; the leaderboard the rest. */}
      <div className="grid gap-4 lg:grid-cols-5 fit:min-h-0 fit:flex-1">
        <Panel title="Cost vs quality" subtitle="Each point is one configuration. Outlined points sit on the Pareto frontier." info="Lower cost per success and higher quality are better." className="lg:col-span-3" fill="chart">
          <Chart fill ariaLabel="Scatter plot of cost per successful task against quality" option={costQuality(d, t)} height={340} />
        </Panel>
        <Panel title="Model leaderboard" subtitle="Ranked by success rate" fill="list" className="lg:col-span-2">
          <Leaderboard rows={d.leaderboard} />
        </Panel>
      </div>
    </div>
  );
}

function MiniStat({ l, v, title }: { l: string; v: string; title?: string }) {
  return (
    <div title={title}>
      <div className="text-xs text-muted-foreground">{l}</div>
      <div className="tabular mt-1 text-sm font-medium">{v}</div>
    </div>
  );
}

function Leaderboard({ rows }: { rows: any[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-muted-foreground">
          <tr><th className="pb-2 font-normal">Model</th><th className="pb-2 pl-4 text-right font-normal">Success</th><th className="pb-2 pl-4 text-right font-normal">Quality</th><th className="pb-2 pl-4 text-right font-normal whitespace-nowrap">Cost / success</th><th className="pb-2 pl-4 text-right font-normal">P50</th></tr>
        </thead>
        <tbody className="divide-y">
          {rows.map((r, i) => (
            <tr key={`${r.provider}/${r.model}`}>
              <td className="py-2 pr-2">
                <span className="mr-3 font-mono text-xs text-muted-foreground tabular">{i + 1}</span>{r.model}{" "}
                {r.insufficient_sample && <Pill tone="warning" title="Fewer than 10 tasks">small n</Pill>}
              </td>
              <td className="tabular py-2 pl-4 text-right font-mono whitespace-nowrap" title={ciText(r.success_rate_ci)}>{pct(r.success_rate)}</td>
              <td className="tabular py-2 pl-4 text-right font-mono">{r.quality == null ? "—" : (r.quality * 100).toFixed(0)}</td>
              <td className="tabular py-2 pl-4 text-right font-mono">{usd(r.cost_per_success)}</td>
              <td className="tabular py-2 pl-4 text-right font-mono whitespace-nowrap">{secs(r.latency_p50_ms)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Recommendations({ recs, sim }: { recs: any[]; sim: boolean }) {
  if (!recs.length)
    return (
      <Empty title="No recommendations yet">
        The optimization engine that turns experiment evidence into recommendations arrives in Phase 3.
      </Empty>
    );
  return (
    <ul className="space-y-3">
      {recs.map((r) => (
        <li key={r.id} className="rounded-lg border bg-elevated/40 p-3">
          <div className="flex items-start justify-between gap-2">
            <p className="text-sm font-medium">{r.title}</p>
            {sim && <SimulatedBadge />}
          </div>
          <p className="mt-1 text-xs text-muted-foreground">{r.current} → {r.recommended}</p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            <Pill tone={r.expected_cost_reduction_pct >= 0 ? "success" : "warning"}>
              {r.expected_cost_reduction_pct >= 0 ? `−${r.expected_cost_reduction_pct}% cost` : `+${-r.expected_cost_reduction_pct}% cost`}
            </Pill>
            <Pill>{r.expected_quality_impact}</Pill>
            <Pill>n = {r.sample_size}</Pill>
          </div>
          <p className="mt-2 text-xs text-muted-foreground">Uncertainty: {r.uncertainty}. Validate with: {r.validation_experiment}</p>
        </li>
      ))}
    </ul>
  );
}

function ParetoList({ points }: { points: any[] }) {
  const front = points.filter((p) => p.pareto).sort((a, b) => a.cost_per_success - b.cost_per_success);
  if (!front.length) return <Empty title="Not enough priced runs to draw a frontier" />;
  return (
    <ol className="space-y-2 text-sm">
      {front.map((p) => (
        <li key={p.label} className="flex items-center justify-between gap-3 rounded-md bg-elevated/40 px-3 py-2">
          <span className="min-w-0 truncate" title={p.label}>{p.label}</span>
          <span className="tabular shrink-0 font-mono text-xs text-muted-foreground">{usd(p.cost_per_success)} · quality {(p.quality * 100).toFixed(0)}</span>
        </li>
      ))}
    </ol>
  );
}

function LiveActivity({ source }: { source: string }) {
  const { data } = useApi<any[]>(`/api/experiments?source=live`, 5000);
  const running = (data ?? []).filter((e) => ["running", "queued", "paused"].includes(e.status));
  return (
    <Panel title="Live execution activity" actions={<Link href="/live" className="text-xs text-primary hover:underline">Open live view</Link>} fill="list">
      {running.length === 0 ? (
        <Empty title="Nothing running right now">
          {source === "demo" ? "This panel always shows real experiments, never demo data." : "Start an experiment to watch its agents work in real time."}
        </Empty>
      ) : (
        <ul className="space-y-2">
          {running.map((e) => {
            const done = Object.entries(e.run_counts ?? {}).filter(([s]) => s !== "pending" && s !== "running").reduce((a, [, n]) => a + (n as number), 0);
            return (
              <li key={e.id}>
                <Link href={`/experiments/${e.id}`} className="block rounded-md bg-elevated/40 px-3 py-2 transition-colors hover:bg-elevated">
                  <div className="flex items-center justify-between text-sm"><span className="truncate">{e.name}</span><StatusPill status={e.status} /></div>
                  <div className="mt-2 h-1.5 overflow-hidden rounded bg-secondary"><div className="h-full origin-left bg-primary transition-transform duration-300 ease-[var(--ease)]" style={{ transform: `scaleX(${e.total_runs ? done / e.total_runs : 0})` }} /></div>
                  <div className="mt-1 font-mono text-xs text-muted-foreground tabular">{done} of {e.total_runs} runs</div>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}

/* ---------- chart options ---------- */

function costQuality(d: Dash, t: ChartTheme) {
  const pts = d.cost_quality.filter((p: any) => p.quality != null && p.cost_per_success != null);
  const archs = [...new Set(pts.map((p: any) => p.architecture))] as string[];
  const front = pts.filter((p: any) => p.pareto).sort((a: any, b: any) => a.cost_per_success - b.cost_per_success);
  const b = base(t);
  return {
    ...b,
    // Architectures take the quiet hues; the accent is kept for the frontier.
    color: t.series.slice(1),
    legend: { ...b.legendStyle, top: 0, right: 0 },
    grid: { ...b.grid, top: 32, bottom: 24 },
    tooltip: { ...b.tooltip, trigger: "item", formatter: (p: any) => `<b>${p.data.label}</b><br/>Cost / success: ${usd(p.data.value[0])}<br/>Quality: ${(p.data.value[1] * 100).toFixed(0)}<br/>Success: ${pct(p.data.sr)}` },
    xAxis: { ...b.xAxis, type: "value", name: "Cost per success ($)", nameLocation: "middle", nameGap: 26, scale: true },
    yAxis: { ...b.yAxis, type: "value", name: "Quality", min: (v: any) => Math.max(0, Math.floor(v.min * 10) / 10), max: 1 },
    series: [...archs.map((a) => ({
      name: ARCH_NAMES[a] ?? a,
      type: "scatter",
      symbolSize: 12,
      data: pts.filter((p: any) => p.architecture === a).map((p: any) => ({
        value: [p.cost_per_success, p.quality], label: p.label, sr: p.success_rate,
        itemStyle: p.pareto ? { borderColor: t.accent, borderWidth: 2 } : { opacity: 0.7 },
      })),
    })),
    ...(front.length > 1 ? [{
      name: "Pareto frontier", type: "line", silent: true, symbol: "none", z: 1, tooltip: { show: false },
      lineStyle: { color: t.accent, width: 1.5 }, itemStyle: { color: t.accent },
      data: front.map((p: any) => [p.cost_per_success, p.quality]),
    }] : [])],
  };
}

function history(d: Dash, t: ChartTheme) {
  const b = base(t);
  return {
    ...b,
    legend: { ...b.legendStyle, top: 0, right: 0 },
    grid: { ...b.grid, top: 32 },
    tooltip: { ...b.tooltip, trigger: "axis" },
    xAxis: { ...b.xAxis, type: "category", data: d.history.map((h: any) => h.week) },
    yAxis: [
      { ...b.yAxis, type: "value", max: 1, axisLabel: { ...b.yAxis.axisLabel, formatter: (v: number) => `${Math.round(v * 100)}%` } },
      { ...b.yAxis, type: "value", splitLine: { show: false }, axisLabel: { ...b.yAxis.axisLabel, formatter: (v: number) => `$${v}` } },
    ],
    series: [
      { name: "Success rate", type: "line", smooth: true, showSymbol: false, itemStyle: { color: t.accent }, lineStyle: { width: 2 }, data: d.history.map((h: any) => h.success_rate) },
      { name: "Quality", type: "line", smooth: true, showSymbol: false, itemStyle: { color: t.muted }, lineStyle: { width: 1.5 }, data: d.history.map((h: any) => h.quality) },
      { name: "Spend", type: "bar", yAxisIndex: 1, barMaxWidth: 14, itemStyle: { color: t.muted, opacity: 0.3, borderRadius: [2, 2, 0, 0] }, data: d.history.map((h: any) => +h.spend_usd.toFixed(4)) },
    ],
  };
}

function architectures(d: Dash, t: ChartTheme) {
  const b = base(t);
  const rows = d.architectures;
  return {
    ...b,
    legend: { ...b.legendStyle, top: 0, right: 0 },
    grid: { ...b.grid, top: 32 },
    tooltip: { ...b.tooltip, trigger: "axis" },
    xAxis: { ...b.xAxis, type: "category", data: rows.map((r: any) => ARCH_NAMES[r.architecture] ?? r.architecture) },
    yAxis: [
      { ...b.yAxis, type: "value", max: 1, axisLabel: { ...b.yAxis.axisLabel, formatter: (v: number) => `${Math.round(v * 100)}%` } },
      { ...b.yAxis, type: "value", splitLine: { show: false }, axisLabel: { ...b.yAxis.axisLabel, formatter: (v: number) => `$${v}` } },
    ],
    series: [
      { name: "Success rate", type: "bar", barMaxWidth: 28, itemStyle: { color: t.muted, opacity: 0.45, borderRadius: [3, 3, 0, 0] }, data: rows.map((r: any) => r.success_rate) },
      { name: "Cost / success", type: "line", yAxisIndex: 1, symbolSize: 7, itemStyle: { color: t.accent }, data: rows.map((r: any) => r.cost_per_success) },
    ],
  };
}

function failures(d: Dash, t: ChartTheme) {
  const b = base(t);
  const rows = [...d.failures].reverse();
  return {
    ...b,
    tooltip: { ...b.tooltip, trigger: "item" },
    xAxis: { ...b.xAxis, type: "value" },
    yAxis: { ...b.yAxis, type: "category", data: rows.map((r: any) => label(r.type)) },
    series: [{ type: "bar", barMaxWidth: 14, itemStyle: { color: t.danger, opacity: 0.85, borderRadius: [0, 3, 3, 0] }, data: rows.map((r: any) => r.count) }],
  };
}

function qualityLatency(d: Dash, t: ChartTheme) {
  const b = base(t);
  const pts = d.cost_quality.filter((p: any) => p.quality != null && p.latency_p50_ms != null);
  return {
    ...b,
    grid: { ...b.grid, bottom: 24 },
    tooltip: { ...b.tooltip, trigger: "item", formatter: (p: any) => `<b>${p.data.label}</b><br/>P50: ${secs(p.data.value[0] * 1000)}<br/>Quality: ${(p.data.value[1] * 100).toFixed(0)}` },
    xAxis: { ...b.xAxis, type: "value", name: "Median latency (s)", nameLocation: "middle", nameGap: 26 },
    yAxis: { ...b.yAxis, type: "value", max: 1, name: "Quality" },
    series: [{ type: "scatter", symbolSize: 10, itemStyle: { color: t.series[1] }, data: pts.map((p: any) => ({ value: [p.latency_p50_ms / 1000, p.quality], label: p.label })) }],
  };
}

function tokens(d: Dash, t: ChartTheme) {
  const b = base(t);
  return {
    ...b,
    legend: { ...b.legendStyle, top: 0, right: 0 },
    grid: { ...b.grid, top: 32 },
    tooltip: { ...b.tooltip, trigger: "axis" },
    xAxis: { ...b.xAxis, type: "value", axisLabel: { ...b.xAxis.axisLabel, formatter: (v: number) => num(v) } },
    yAxis: { ...b.yAxis, type: "category", data: d.tokens_by_model.map((r: any) => (r.provider ? `${r.model} (${r.provider})` : r.model)) },
    series: [
      { name: "Input", type: "bar", stack: "t", barMaxWidth: 16, itemStyle: { color: t.muted, opacity: 0.45 }, data: d.tokens_by_model.map((r: any) => r.input) },
      { name: "Output", type: "bar", stack: "t", barMaxWidth: 16, itemStyle: { color: t.accent }, data: d.tokens_by_model.map((r: any) => r.output) },
    ],
  };
}

function latency(d: Dash, t: ChartTheme) {
  const b = base(t);
  return {
    ...b,
    tooltip: { ...b.tooltip, trigger: "axis" },
    xAxis: { ...b.xAxis, type: "category", data: d.latency_histogram.map((h: any) => `${h.from_s.toFixed(0)}–${h.to_s.toFixed(0)}s`) },
    yAxis: { ...b.yAxis, type: "value", name: "Runs" },
    series: [{ type: "bar", barCategoryGap: "8%", itemStyle: { color: t.muted, opacity: 0.55 }, data: d.latency_histogram.map((h: any) => h.count) }],
  };
}

function agents(d: Dash, t: ChartTheme) {
  const b = base(t);
  const rows = [...d.agents].reverse();
  return {
    ...b,
    tooltip: { ...b.tooltip, trigger: "axis" },
    xAxis: { ...b.xAxis, type: "value", axisLabel: { ...b.xAxis.axisLabel, formatter: (v: number) => `$${v}` } },
    yAxis: { ...b.yAxis, type: "category", data: rows.map((r: any) => label(r.agent)) },
    series: [{ name: "Cost", type: "bar", barMaxWidth: 12, itemStyle: { color: t.muted, opacity: 0.55, borderRadius: [0, 3, 3, 0] }, data: rows.map((r: any) => +r.cost_usd.toFixed(4)) }],
  };
}

function forecast(d: Dash, t: ChartTheme) {
  const b = base(t);
  const months = [...d.monthly_spend.map((m: any) => m.month), ...d.forecast.map((f: any) => f.month)];
  return {
    ...b,
    legend: { ...b.legendStyle, top: 0, right: 0 },
    grid: { ...b.grid, top: 32 },
    tooltip: { ...b.tooltip, trigger: "axis" },
    xAxis: { ...b.xAxis, type: "category", data: months },
    yAxis: { ...b.yAxis, type: "value", axisLabel: { ...b.yAxis.axisLabel, formatter: (v: number) => `$${v}` } },
    series: [
      { name: "Actual", type: "bar", stack: "s", barMaxWidth: 22, data: [...d.monthly_spend.map((m: any) => +m.spend_usd.toFixed(3)), ...d.forecast.map(() => null)] },
      { name: "Projected", type: "bar", stack: "s", barMaxWidth: 22, itemStyle: { color: t.raised, borderColor: t.muted, borderType: "dashed", borderWidth: 1 }, data: [...d.monthly_spend.map(() => null), ...d.forecast.map((f: any) => +f.projected_usd.toFixed(3))] },
    ],
  };
}

function heatmap(d: Dash, t: ChartTheme) {
  const b = base(t);
  const models = [...new Set(d.heatmap.map((h: any) => h.model))] as string[];
  const cats = [...new Set(d.heatmap.map((h: any) => h.category))].sort() as string[];
  return {
    ...b,
    grid: { ...b.grid, bottom: 50 },
    tooltip: { ...b.tooltip, formatter: (p: any) => `${models[p.data[1]]}<br/>${label(cats[p.data[0]])}: ${p.data[2] == null ? "no data" : pct(p.data[2])} (${p.data[3]} runs)` },
    xAxis: { ...b.xAxis, type: "category", data: cats.map((c) => label(c)), axisLabel: { ...b.xAxis.axisLabel, rotate: 30, interval: 0 } },
    yAxis: { ...b.yAxis, type: "category", data: models, axisLabel: { ...b.yAxis.axisLabel, interval: 0 } },
    visualMap: { dimension: 2, min: 0, max: 1, calculable: false, orient: "horizontal", left: "center", bottom: 0, itemHeight: 120, textStyle: { color: t.muted, fontSize: 10 }, inRange: { color: [t.danger, t.raised, t.success] }, formatter: (v: number) => `${Math.round(v * 100)}%` },
    series: [{ type: "heatmap", data: d.heatmap.map((h: any) => [cats.indexOf(h.category), models.indexOf(h.model), h.success_rate, h.runs]), itemStyle: { borderColor: t.card, borderWidth: 2, borderRadius: 3 } }],
  };
}
