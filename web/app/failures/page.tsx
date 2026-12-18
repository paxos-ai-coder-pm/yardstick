"use client";

import Link from "next/link";
import { useAppState } from "@/components/app-state";
import { base, Chart, useChartTheme } from "@/components/chart";
import { Empty, ErrorNote, Loading, NativeSelect, PageHeader, Panel, Pill, SimulatedBadge, Stat } from "@/components/ui-bits";
import { ARCH_NAMES, date, label, num, pct } from "@/lib/format";
import { useApi, useSourceState } from "@/lib/use-api";

const SOURCE: Record<string, string> = {
  provider: "Provider error", runner: "Agent runner", grader: "Grader", judge: "LLM judge", communication: "Between agents",
  budget: "Budget rules", simulated: "Simulated", unclassified: "Unclassified",
};

export default function FailuresPage() {
  const { source } = useAppState();
  const [exp, setExp] = useSourceState(source, "");
  const [arch, setArch] = useSourceState(source, "");
  const opts = useApi<any>(`/api/dashboard/filters?source=${source}`).data;
  const qs = new URLSearchParams({ source, ...(exp ? { experiment_id: exp } : {}), ...(arch ? { architecture: arch } : {}) });
  const { data, error } = useApi<any>(`/api/failures?${qs}`);
  const t = useChartTheme();

  const b = t ? base(t) : null;
  const typeOpt = data && t && b ? {
    ...b, grid: { ...b.grid, left: 8, top: 8 }, tooltip: { ...b.tooltip, trigger: "axis", axisPointer: { type: "shadow" } },
    xAxis: { ...b.xAxis, type: "value", minInterval: 1 },
    yAxis: { ...b.yAxis, type: "category", inverse: true, data: data.by_type.map((x: any) => x.label) },
    series: [{ type: "bar", barMaxWidth: 16, data: data.by_type.map((x: any) => x.count), itemStyle: { color: t.danger, borderRadius: [0, 3, 3, 0] } }],
  } : null;
  const rateBar = (rows: any[], name: (k: string) => string) => t && b ? {
    ...b, grid: { ...b.grid, top: 8 }, tooltip: { ...b.tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: number) => pct(v) },
    xAxis: { ...b.xAxis, type: "category", data: rows.map((r) => name(r.key)), axisLabel: { ...b.xAxis.axisLabel, interval: 0, rotate: rows.length > 5 ? 30 : 0 } },
    yAxis: { ...b.yAxis, type: "value", max: 1, axisLabel: { ...b.yAxis.axisLabel, formatter: (v: number) => `${Math.round(v * 100)}%` } },
    series: [{ type: "bar", barMaxWidth: 32, data: rows.map((r) => r.rate), itemStyle: { color: t.muted, opacity: 0.55, borderRadius: [3, 3, 0, 0] } }],
  } : null;
  const types: string[] = data ? data.by_type.map((x: any) => x.type) : [];
  const stackOpt = data && t && b ? {
    ...b, grid: { ...b.grid, top: 36 }, legend: { ...b.legendStyle, top: 0, type: "scroll" },
    tooltip: { ...b.tooltip, trigger: "axis", axisPointer: { type: "shadow" } },
    xAxis: { ...b.xAxis, type: "category", data: data.architecture_by_type.map((r: any) => ARCH_NAMES[r.architecture] ?? r.architecture) },
    yAxis: { ...b.yAxis, type: "value", minInterval: 1 },
    series: types.map((ty) => ({ name: label(ty), type: "bar", stack: "x", barMaxWidth: 40, data: data.architecture_by_type.map((r: any) => r[ty] ?? 0) })),
  } : null;
  const weekOpt = data && t && b && data.weekly.length > 1 ? {
    ...b, tooltip: { ...b.tooltip, trigger: "axis", valueFormatter: (v: number) => pct(v) },
    xAxis: { ...b.xAxis, type: "category", data: data.weekly.map((w: any) => w.week) },
    yAxis: { ...b.yAxis, type: "value", axisLabel: { ...b.yAxis.axisLabel, formatter: (v: number) => `${Math.round(v * 100)}%` } },
    series: [{ name: "Failure rate", type: "line", smooth: true, symbolSize: 5, data: data.weekly.map((w: any) => w.rate), areaStyle: { opacity: 0.08 }, itemStyle: { color: t.danger } }],
  } : null;

  return (
    <div>
      <PageHeader title="Failure analysis" description="Where, when and why runs fail. Each failure is classified by fixed rules from recorded evidence; open one to see that evidence, the full trace, and replay it with changes." showSource />
      <div className="mb-4 flex flex-wrap gap-2">
        <NativeSelect aria-label="Experiment" className="w-72" value={exp} onChange={(e) => setExp(e.target.value)}>
          <option value="">All experiments</option>
          {opts?.experiments.map((e: any) => <option key={e.id} value={e.id}>{e.name}</option>)}
        </NativeSelect>
        <NativeSelect aria-label="Architecture" className="w-48" value={arch} onChange={(e) => setArch(e.target.value)}>
          <option value="">All architectures</option>
          {opts?.architectures.map((a: string) => <option key={a} value={a}>{ARCH_NAMES[a] ?? a}</option>)}
        </NativeSelect>
        {source === "demo" && <SimulatedBadge className="self-center" />}
      </div>
      {error && !data ? <ErrorNote error={error} /> : !data ? <Loading /> : data.attempted === 0 ? (
        <Empty title="No finished runs yet">Failures appear here once experiment runs finish.</Empty>
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-4 rounded-xl border bg-card p-4 sm:grid-cols-4">
            <Stat label="Runs attempted" value={num(data.attempted)} />
            <Stat label="Failed" value={num(data.failed)} tone={data.failed ? "danger" : undefined} />
            <Stat label="Failure rate" value={pct(data.failure_rate)} />
            <Stat label="Most common" value={<span className="text-base">{data.by_type[0]?.label ?? "—"}</span>} sub={data.by_type[0] ? `${data.by_type[0].count} runs` : undefined} />
          </div>
          {data.failed === 0 ? <Empty title="No failures">Every attempted run in this selection succeeded.</Empty> : (
            <>
              <div className="grid gap-4 lg:grid-cols-2">
                <Panel title="Why: failure types" subtitle="Classified from provider errors, step records, grader output and judge scores.">
                  <Chart ariaLabel="Failed runs by failure type" option={typeOpt} height={Math.max(160, data.by_type.length * 30)} />
                </Panel>
                <Panel title="Where: agent and detector" subtitle="The agent where the failure surfaced, and what detected it.">
                  <div className="grid gap-4 sm:grid-cols-2">
                    <ul className="space-y-1 text-sm">
                      {data.by_agent.map((a: any) => (
                        <li key={a.agent} className="flex justify-between gap-2"><span className="truncate">{a.agent === "(evaluation)" ? "Final answer (evaluation)" : label(a.agent)}</span><span className="tabular text-muted-foreground">{a.count}</span></li>
                      ))}
                    </ul>
                    <ul className="space-y-1 text-sm">
                      {data.by_source.map((s: any) => (
                        <li key={s.source} className="flex justify-between gap-2"><span>{SOURCE[s.source] ?? s.source}</span><span className="tabular text-muted-foreground">{s.count}</span></li>
                      ))}
                      {data.by_stage.length > 0 && <li className="pt-2 text-xs text-muted-foreground">By stage: {data.by_stage.map((s: any) => `stage ${s.stage}: ${s.count}`).join(", ")}</li>}
                    </ul>
                  </div>
                </Panel>
              </div>
              <div className="grid gap-4 lg:grid-cols-2">
                <Panel title="Failure types by architecture"><Chart ariaLabel="Failure types stacked by architecture" option={stackOpt} height={260} /></Panel>
                <Panel title="When: failure rate by week">{weekOpt ? <Chart ariaLabel="Weekly failure rate" option={weekOpt} height={260} /> : <p className="text-sm text-muted-foreground">Needs runs in at least two different weeks.</p>}</Panel>
              </div>
              <div className="grid gap-4 lg:grid-cols-3">
                <Panel title="Failure rate by model"><Chart ariaLabel="Failure rate by model" option={rateBar(data.by_model, (k) => k)} height={220} /></Panel>
                <Panel title="Failure rate by task category"><Chart ariaLabel="Failure rate by category" option={rateBar(data.by_category, label)} height={220} /></Panel>
                <Panel title="Failure rate by difficulty"><Chart ariaLabel="Failure rate by difficulty" option={rateBar(data.by_difficulty, label)} height={220} /></Panel>
              </div>
              <Panel title="Failed runs" subtitle="Most recent first. Open a run for its full trace, the evidence and a replay.">
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[860px] text-sm">
                    <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-2 font-normal">Run</th><th className="pb-2 font-normal">Task</th><th className="pb-2 font-normal">Configuration</th><th className="pb-2 font-normal">Type</th><th className="pb-2 font-normal">Where</th><th className="pb-2 font-normal">First evidence</th><th className="pb-2 font-normal">When</th></tr></thead>
                    <tbody className="divide-y align-top">
                      {data.recent.map((r: any) => (
                        <tr key={r.id} className="hover:bg-secondary/40">
                          <td className="py-2"><Link className="font-mono text-xs text-primary hover:underline" href={`/traces/${r.id}`}>#{r.id}</Link></td>
                          <td className="py-2"><span className="font-mono text-xs text-muted-foreground">{r.task_key}</span> {r.task_name}</td>
                          <td className="py-2 text-xs">{ARCH_NAMES[r.architecture] ?? r.architecture}<div className="text-muted-foreground">{r.model}</div></td>
                          <td className="py-2"><Pill>{r.failure_label}</Pill></td>
                          <td className="py-2 text-xs">{r.location ?? "—"}</td>
                          <td className="max-w-[340px] py-2 text-xs text-muted-foreground"><span className="line-clamp-2">{r.summary}</span></td>
                          <td className="py-2 text-xs text-muted-foreground">{date(r.finished_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Panel>
            </>
          )}
          <Panel title="Failure taxonomy" subtitle="The 15 types runs are classified into, with the default corrective action for each.">
            <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
              {data.taxonomy.map((x: any) => (
                <div key={x.key} className="text-sm"><div className="font-medium">{x.label}</div><div className="text-xs text-muted-foreground">{x.description}</div></div>
              ))}
            </div>
          </Panel>
        </div>
      )}
    </div>
  );
}
