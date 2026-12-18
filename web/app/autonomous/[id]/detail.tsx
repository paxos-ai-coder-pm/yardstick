"use client";

import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { ArrowLeft, Play, RotateCcw, Square } from "lucide-react";
import { base, Chart, useChartTheme } from "@/components/chart";
import { Button } from "@/components/ui/button";
import { ErrorNote, Loading, PageHeader, Panel, Pill, Stat, StatusPill } from "@/components/ui-bits";
import { ApiError, post } from "@/lib/api";
import { pct, secs, usd } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const LABEL: Record<string, string> = { cost_per_success: "Cost per successful task", success_rate: "Success rate", quality: "Quality", latency_p95: "P95 latency" };

function metricVal(m: any, metric: string): number | null {
  if (!m) return null;
  return metric === "cost_per_success" ? m.cost_per_success : metric === "success_rate" ? m.success_rate : metric === "quality" ? m.quality : m.latency_p95_ms;
}
function fmt(v: number | null, metric: string) {
  if (v == null) return "—";
  return metric === "cost_per_success" ? usd(v, 5) : metric === "latency_p95" ? secs(v) : pct(v);
}

export function AutonomousDetail({ id }: { id: number }) {
  const { data: r, error, refresh } = useApi<any>(`/api/autonomous/${id}`, 4000);
  const t = useChartTheme();
  const [busy, setBusy] = useState(false);
  if (error) return <ErrorNote error={error} />;
  if (!r) return <Loading />;
  const metric = r.goal.metric;
  const active = ["queued", "running"].includes(r.status);

  async function act(path: string, body?: unknown) {
    setBusy(true);
    try {
      await post(`/api/autonomous/${id}/${path}`, body ?? {});
      refresh();
    } catch (e) {
      const d = (e as ApiError).detail as any;
      if (path === "start" && d?.needs_confirmation && window.confirm(`${d.message} Start anyway?`)) {
        await post(`/api/autonomous/${id}/start`, { confirm: true });
        refresh();
      } else toast.error((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  }

  const base_ = r.iterations.find((i: any) => i.kind === "baseline");
  const cands = r.iterations.filter((i: any) => i.kind === "candidate");
  // Progress: the accepted configuration's target metric after each iteration, and each candidate tried.
  let bestSoFar = metricVal(base_?.metrics, metric);
  const xs = ["Baseline", ...cands.map((c: any) => `#${c.n}`)];
  const bestLine = [bestSoFar];
  const candPts: (number | null)[] = [null];
  for (const c of cands) {
    const v = metricVal(c.candidate_metrics, metric);
    if (c.status === "accepted") bestSoFar = v;
    bestLine.push(bestSoFar);
    candPts.push(v);
  }
  const b = t ? base(t) : null;
  const chart = t && b && base_ ? {
    ...b, legend: { ...b.legendStyle, top: 0 }, grid: { ...b.grid, top: 30 },
    tooltip: { ...b.tooltip, trigger: "axis", valueFormatter: (v: number) => fmt(v, metric) },
    xAxis: { ...b.xAxis, type: "category", data: xs },
    yAxis: { ...b.yAxis, type: "value", axisLabel: { ...b.yAxis.axisLabel, formatter: (v: number) => fmt(v, metric) } },
    series: [
      { name: "Accepted configuration", type: "line", step: "end", data: bestLine, itemStyle: { color: t.series[0] }, symbolSize: 6 },
      { name: "Candidate tried", type: "scatter", data: candPts.map((v, i) => (v == null ? null : { value: v, itemStyle: { color: cands[i - 1]?.status === "accepted" ? t.success : t.danger } })), symbolSize: 11 },
    ],
  } : null;

  return (
    <div>
      <Link href="/autonomous" className="mb-3 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"><ArrowLeft className="size-3.5" /> Autonomous experiments</Link>
      <PageHeader
        title={r.name}
        description={`${LABEL[metric]}: improve by ${r.goal.target_pct}% against the baseline. Each change must have a 95% CI above ${r.goal.step_target_pct ?? r.goal.target_pct}% to be kept.`}
        actions={
          <div className="flex items-center gap-2">
            <StatusPill status={r.status} />
            {r.status === "draft" && <Button size="sm" onClick={() => act("start")} disabled={busy}><Play /> Start</Button>}
            {active && <Button size="sm" variant="outline" onClick={() => act("stop")} disabled={busy || r.stop_requested}><Square /> {r.stop_requested ? "Stopping…" : "Stop"}</Button>}
          </div>
        }
      />
      {r.stop_reason && <div className={cn("mb-4 rounded-lg border px-3 py-2 text-sm", r.status === "failed" ? "border-destructive/25 bg-destructive/5 text-destructive" : "bg-card")}>{r.stop_reason}</div>}
      {r.status === "draft" && r.estimate && (
        <div className="mb-4 rounded-lg border bg-card px-3 py-2 text-sm">Estimate: baseline {usd(r.estimate.baseline_usd, 4)}, about {usd(r.estimate.per_iteration_usd, 4)} per iteration, holdout {usd(r.estimate.holdout_usd, 4)}; worst case {usd(r.estimate.worst_case_usd, 3)} against a hard limit of {usd(r.estimate.max_spend_usd)}. {r.estimate.note}</div>
      )}

      <div className="mb-4 grid grid-cols-2 gap-4 rounded-xl border bg-card p-4 sm:grid-cols-3 lg:grid-cols-6">
        <Stat label="Baseline" value={fmt(metricVal(base_?.metrics, metric), metric)} sub={LABEL[metric]} />
        <Stat label="Current version" value={`v${r.current_version || "—"}`} sub={r.versions.find((v: any) => v.version === r.current_version)?.label} />
        <Stat label="Progress vs baseline" value={r.goal.progress?.improvement_pct != null ? `${r.goal.progress.improvement_pct.toFixed(1)}%` : "—"} sub={r.goal.progress?.ci ? `95% CI ${r.goal.progress.ci[0].toFixed(1)}% to ${r.goal.progress.ci[1].toFixed(1)}%` : "no accepted change yet"} />
        <Stat label="Iterations" value={`${cands.length} / ${r.settings.max_iterations}`} sub={`${cands.filter((c: any) => c.status === "accepted").length} accepted`} />
        <Stat label="Spent" value={usd(r.spent_usd, 4)} sub={`hard limit ${usd(r.settings.max_spend_usd)}`} />
        <Stat label="Holdout" value={<span className="text-base">{r.holdout?.status ?? "not yet"}</span>} tone={r.holdout?.status === "passed" ? "success" : r.holdout?.status === "failed" ? "danger" : undefined} />
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
        <Panel title="Optimization progress" subtitle={`${LABEL[metric]} of the accepted configuration after each iteration; dots are the candidates tried (green kept, red rejected).`}>
          {chart ? <Chart ariaLabel="Target metric by iteration" option={chart} height={260} /> : <p className="text-sm text-muted-foreground">Waiting for the baseline experiment…</p>}
        </Panel>
        <Panel title="Configuration versions" subtitle="Every accepted configuration. Roll back to any of them.">
          {r.versions.length === 0 ? <p className="text-sm text-muted-foreground">The baseline becomes version 1 once measured.</p> : (
            <ul className="space-y-2 text-sm">
              {r.versions.map((v: any) => (
                <li key={v.version} className={cn("rounded-md border p-2", v.version === r.current_version && "border-primary/60")}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium">v{v.version} {v.version === r.current_version && <Pill tone="primary">current</Pill>}</span>
                    {v.version !== r.current_version && !active && <Button size="xs" variant="ghost" onClick={() => act("rollback", { version: v.version })} disabled={busy}><RotateCcw /> Roll back</Button>}
                  </div>
                  <div className="text-xs text-muted-foreground">{v.label}</div>
                  <div className="text-xs text-muted-foreground">{v.source === "baseline" ? "Baseline" : `From iteration ${v.iteration}: ${v.source}`} · {LABEL[metric]} {fmt(metricVal(v.metrics, metric), metric)} · success {pct(v.metrics?.success_rate)}</div>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      {base_?.bottlenecks && (
        <Panel title="Baseline bottlenecks" subtitle="What the loop found in the baseline before changing anything." className="mt-4">
          <ul className="list-disc space-y-0.5 pl-5 text-sm">{base_.bottlenecks.findings.map((f: string) => <li key={f}>{f}</li>)}</ul>
          {base_.bottlenecks.agents?.length > 1 && (
            <table className="mt-3 w-full text-sm">
              <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-1 font-normal">Agent</th><th className="pb-1 font-normal">Share of cost</th><th className="pb-1 font-normal">Share of time</th><th className="pb-1 font-normal">Failure rate</th></tr></thead>
              <tbody className="divide-y">{base_.bottlenecks.agents.map((a: any) => <tr key={a.agent}><td className="py-1">{a.agent}</td><td className="tabular py-1">{pct(a.cost_share, 0)}</td><td className="tabular py-1">{pct(a.latency_share, 0)}</td><td className="tabular py-1">{pct(a.failure_rate, 0)}</td></tr>)}</tbody>
            </table>
          )}
        </Panel>
      )}

      <Panel title="Experiment history" subtitle="Every hypothesis, the change made, the controlled experiment and the decision with its evidence." className="mt-4">
        {r.iterations.length === 0 ? <p className="text-sm text-muted-foreground">Nothing has run yet.</p> : (
          <ol className="space-y-3">
            {r.iterations.map((i: any, k: number) => (
              <li key={k} className="rounded-lg border p-3 text-sm">
                {i.kind === "baseline" && <><div className="font-medium">Baseline: {i.label}</div><div className="text-xs text-muted-foreground">{LABEL[metric]} {fmt(metricVal(i.metrics, metric), metric)} · success {pct(i.metrics?.success_rate)} on {i.metrics?.tasks} tasks · {usd(i.spent_usd, 4)} · <Link className="text-primary hover:underline" href={`/experiments/${i.experiment_id}`}>experiment #{i.experiment_id}</Link>{i.constraints_broken?.length ? <> · <span className="text-warning">baseline breaks: {i.constraints_broken.join("; ")}</span></> : null}</div></>}
                {i.kind === "candidate" && (
                  <>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="font-medium">Iteration {i.n}: {i.change}</div>
                      <Pill tone={i.status === "accepted" ? "success" : i.status === "rejected" ? "danger" : "info"}>{i.status}</Pill>
                    </div>
                    <p className="mt-1 text-muted-foreground"><b className="font-medium text-foreground">Hypothesis.</b> {i.hypothesis}</p>
                    {i.improvement && (
                      <div className="mt-2 grid gap-2 text-xs sm:grid-cols-3">
                        <div className="rounded bg-background/50 p-2"><div className="text-muted-foreground">Control</div>{fmt(metricVal(i.control_metrics, metric), metric)} · success {pct(i.control_metrics?.success_rate)}</div>
                        <div className="rounded bg-background/50 p-2"><div className="text-muted-foreground">Candidate</div>{fmt(metricVal(i.candidate_metrics, metric), metric)} · success {pct(i.candidate_metrics?.success_rate)}</div>
                        <div className="rounded bg-background/50 p-2"><div className="text-muted-foreground">Improvement ({i.improvement.tasks} shared tasks)</div>{i.improvement.improvement_pct == null ? "—" : `${i.improvement.improvement_pct.toFixed(1)}%`}{i.improvement.ci && ` · 95% CI ${i.improvement.ci[0].toFixed(1)}% to ${i.improvement.ci[1].toFixed(1)}%`}</div>
                      </div>
                    )}
                    {i.decision_reason && <p className={cn("mt-2", i.status === "accepted" ? "text-success" : "text-destructive")}>{i.decision_reason}</p>}
                    <div className="mt-1 text-xs text-muted-foreground">{(i.experiment_ids ?? [i.experiment_id]).map((e: number) => <Link key={e} className="mr-2 text-primary hover:underline" href={`/experiments/${e}`}>experiment #{e}</Link>)}{i.spent_usd != null && `· ${usd(i.spent_usd, 4)}`}</div>
                  </>
                )}
                {i.kind === "rollback" && <div className="font-medium">{i.automatic ? "Automatic rollback" : "Rollback"}: v{i.from_version} → v{i.to_version}<div className="text-xs font-normal text-muted-foreground">{i.reason}</div></div>}
              </li>
            ))}
          </ol>
        )}
      </Panel>

      {r.holdout && (
        <Panel title="Holdout validation" subtitle="The final configuration against the original baseline on tasks the loop never saw." className="mt-4">
          {r.holdout.status === "skipped" ? <p className="text-sm text-muted-foreground">{r.holdout.reason}</p> : r.holdout.status === "running" ? <p className="text-sm text-muted-foreground">Running…</p> : (
            <div className="space-y-2 text-sm">
              <p><Pill tone={r.holdout.status === "passed" ? "success" : "danger"}>{r.holdout.status}</Pill> {LABEL[metric]}: baseline {fmt(metricVal(r.holdout.baseline_metrics, metric), metric)}, final {fmt(metricVal(r.holdout.final_metrics, metric), metric)}{r.holdout.improvement?.improvement_pct != null && ` (${r.holdout.improvement.improvement_pct.toFixed(1)}% better${r.holdout.improvement.ci ? `, 95% CI ${r.holdout.improvement.ci[0].toFixed(1)}% to ${r.holdout.improvement.ci[1].toFixed(1)}%` : ""})`}. Success: baseline {pct(r.holdout.baseline_metrics?.success_rate)}, final {pct(r.holdout.final_metrics?.success_rate)}.</p>
              {r.holdout.constraints_broken?.length > 0 && <p className="text-destructive">Broken on holdout: {r.holdout.constraints_broken.join("; ")}</p>}
              {r.holdout.rolled_back && <p className="text-warning">Rolled back automatically from v{r.holdout.rolled_back.from_version} to v{r.holdout.rolled_back.to_version}: {r.holdout.rolled_back.reason}.</p>}
              {r.holdout.note && <p className="text-xs text-muted-foreground">{r.holdout.note}</p>}
              <div className="text-xs">{r.holdout.experiment_ids?.map((e: number) => <Link key={e} className="mr-2 text-primary hover:underline" href={`/experiments/${e}`}>experiment #{e}</Link>)}</div>
            </div>
          )}
        </Panel>
      )}
    </div>
  );
}
