"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { FlaskConical, Play, TriangleAlert, X } from "lucide-react";
import { useAppState } from "@/components/app-state";
import { base, Chart, useChartTheme } from "@/components/chart";
import { Button } from "@/components/ui/button";
import { Empty, Field, inputCls, Loading, NativeSelect, PageHeader, Panel, Pill, SimulatedBadge } from "@/components/ui-bits";
import { ApiError, post } from "@/lib/api";
import { ARCH_NAMES, num, pct, secs, usd } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const STATUS_TONE: Record<string, "success" | "info" | "danger" | "muted"> = { meets: "success", likely: "info", fails: "danger", unknown: "muted" };
const OBJECTIVES: [string, string][] = [["balanced", "Balance cost, quality, latency and reliability"], ["min_cost", "Minimize cost"], ["max_quality", "Maximize quality"], ["min_latency", "Minimize latency"], ["max_success", "Maximize task completion"]];

type C = { min_quality: string; min_success_rate: string; max_cost_per_success_usd: string; max_execution_time_s: string; max_p95_latency_s: string; monthly_budget_usd: string; local_only: boolean; preferred_providers: string[] };
const EMPTY: C = { min_quality: "", min_success_rate: "0.8", max_cost_per_success_usd: "", max_execution_time_s: "", max_p95_latency_s: "60", monthly_budget_usd: "", local_only: false, preferred_providers: [] };

export default function OptimizationPage() {
  const { source } = useAppState();
  const src = source === "imported" ? "live" : source;
  const [c, setC] = useState<C>(EMPTY);
  const [objective, setObjective] = useState("balanced");
  const [volume, setVolume] = useState("10000");
  const [current, setCurrent] = useState("");
  const [res, setRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const recs = useApi<any[]>(`/api/recommendations?source=${src}`);
  const t = useChartTheme();

  useEffect(() => { setRes(null); setCurrent(""); }, [src]);

  async function analyze() {
    setBusy(true);
    const num_ = (v: string) => (v === "" ? null : Number(v));
    try {
      const cur = current ? res?.candidates.find((x: any) => x.key === current) : null;
      const r = await post<any>("/api/optimizer/analyze", {
        source: src, objective, monthly_volume: Number(volume) || 10000,
        current: cur ? { agent_configuration_id: cur.agent_configuration_id, provider_key: cur.provider_key, model_id: cur.model_id } : null,
        constraints: {
          min_quality: num_(c.min_quality), min_success_rate: num_(c.min_success_rate), max_cost_per_success_usd: num_(c.max_cost_per_success_usd),
          max_execution_time_s: num_(c.max_execution_time_s), max_p95_latency_s: num_(c.max_p95_latency_s), monthly_budget_usd: num_(c.monthly_budget_usd),
          local_only: c.local_only, preferred_providers: c.preferred_providers,
        },
      });
      setRes(r);
      if (r.empty) toast.message(r.message);
      else setCurrent(r.current.key);
      recs.refresh();
    } catch (e) {
      toast.error((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  }

  const set = (k: keyof C) => (e: React.ChangeEvent<HTMLInputElement>) => setC({ ...c, [k]: e.target.value });
  const providers: string[] = res && !res.empty ? [...new Set<string>(res.candidates.map((x: any) => x.provider_key))] : [];
  const b = t ? base(t) : null;
  const scatter = res && !res.empty && t && b ? {
    ...b, grid: { ...b.grid, top: 30, right: 24 }, legend: { ...b.legendStyle, top: 0 },
    tooltip: { ...b.tooltip, formatter: (p: any) => `${p.data.label}<br/>Cost per success ${usd(p.data.value[0])}<br/>Quality ${(p.data.value[1] * 100).toFixed(0)}` },
    xAxis: { ...b.xAxis, type: "value", name: "Cost per successful task", nameLocation: "middle", nameGap: 26, axisLabel: { ...b.xAxis.axisLabel, formatter: (v: number) => usd(v) } },
    yAxis: { ...b.yAxis, type: "value", name: "Quality", min: (v: any) => Math.max(0, Math.floor(v.min * 10) / 10), max: 1 },
    series: [
      { name: "Meets constraints", type: "scatter", symbolSize: 14, itemStyle: { color: t.success }, data: res.candidates.filter((x: any) => x.feasible && x.metrics.cost_per_success != null && x.metrics.quality != null).map((x: any) => ({ value: [x.metrics.cost_per_success, x.metrics.quality], label: x.label })) },
      { name: "Breaks a constraint", type: "scatter", symbolSize: 10, itemStyle: { color: t.danger, opacity: 0.7 }, data: res.candidates.filter((x: any) => !x.feasible && x.metrics.cost_per_success != null && x.metrics.quality != null).map((x: any) => ({ value: [x.metrics.cost_per_success, x.metrics.quality], label: x.label })) },
      { name: "Pareto frontier", type: "line", symbol: "none", lineStyle: { type: "dashed", color: t.muted }, data: res.candidates.filter((x: any) => x.pareto && x.metrics.cost_per_success != null).map((x: any) => [x.metrics.cost_per_success, x.metrics.quality]).sort((p: number[], q: number[]) => p[0] - q[0]) },
    ],
  } : null;

  return (
    <div>
      <PageHeader title="Optimization engine" description="Set your business constraints and objective. The engine checks every measured configuration against them, finds the best one and turns the evidence into recommendations you can validate." showSource />
      {source === "imported" && <p className="mb-3 text-sm text-muted-foreground">Imported runs can&apos;t be re-run, so the engine works on live data here.</p>}
      <div className="grid gap-4 xl:grid-cols-[340px_minmax(0,1fr)]">
        <Panel title="Constraints and objective" subtitle="Blank means no limit.">
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <Field label="Min success rate (0–1)"><input className={inputCls} type="number" step="0.05" min={0} max={1} value={c.min_success_rate} onChange={set("min_success_rate")} /></Field>
              <Field label="Min quality (0–1)"><input className={inputCls} type="number" step="0.05" min={0} max={1} value={c.min_quality} onChange={set("min_quality")} /></Field>
              <Field label="Max cost per success ($)"><input className={inputCls} type="number" step="0.001" min={0} value={c.max_cost_per_success_usd} onChange={set("max_cost_per_success_usd")} /></Field>
              <Field label="Max P95 latency (s)"><input className={inputCls} type="number" min={0} value={c.max_p95_latency_s} onChange={set("max_p95_latency_s")} /></Field>
              <Field label="Max execution time (s)"><input className={inputCls} type="number" min={0} value={c.max_execution_time_s} onChange={set("max_execution_time_s")} /></Field>
              <Field label="Monthly spend limit ($)"><input className={inputCls} type="number" min={0} value={c.monthly_budget_usd} onChange={set("monthly_budget_usd")} /></Field>
            </div>
            <Field label="Monthly task volume" hint="Used for the monthly spend limit."><input className={inputCls} type="number" min={1} value={volume} onChange={(e) => setVolume(e.target.value)} /></Field>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={c.local_only} onChange={(e) => setC({ ...c, local_only: e.target.checked })} /> Local-only execution</label>
            {providers.length > 0 && (
              <fieldset>
                <legend className="mb-1 text-xs font-medium text-muted-foreground">Preferred providers (none checked = any)</legend>
                <div className="flex flex-wrap gap-3 text-sm">
                  {providers.map((p) => (
                    <label key={p} className="flex items-center gap-1.5"><input type="checkbox" checked={c.preferred_providers.includes(p)} onChange={(e) => setC({ ...c, preferred_providers: e.target.checked ? [...c.preferred_providers, p] : c.preferred_providers.filter((x) => x !== p) })} /> {p}</label>
                  ))}
                </div>
              </fieldset>
            )}
            <Field label="Objective">
              <NativeSelect value={objective} onChange={(e) => setObjective(e.target.value)}>{OBJECTIVES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</NativeSelect>
            </Field>
            {res && !res.empty && (
              <Field label="Current configuration" hint="What you run today; recommendations compare against it.">
                <NativeSelect value={current} onChange={(e) => setCurrent(e.target.value)}>{res.candidates.map((x: any) => <option key={x.key} value={x.key}>{x.label}</option>)}</NativeSelect>
              </Field>
            )}
            <Button className="w-full" onClick={analyze} disabled={busy}><Play /> {busy ? "Analyzing…" : "Analyze"}</Button>
          </div>
        </Panel>

        <div className="min-w-0 space-y-4">
          {!res ? (
            <Empty title="Run an analysis">Set constraints and press Analyze. The engine uses every graded run in {src === "demo" ? "the demo data" : "your live experiments"}.</Empty>
          ) : res.empty ? (
            <Empty title="Nothing to analyze">{res.message}</Empty>
          ) : (
            <>
              {src === "demo" && <div className="flex items-center gap-2 text-sm"><SimulatedBadge /> <span className="text-muted-foreground">Simulated data: recommendations show how the engine works, not real savings.</span></div>}
              <div className="grid gap-3 sm:grid-cols-3">
                <Box title="Configurations measured" value={num(res.candidates.length)} sub={`${res.feasible_count} meet every constraint`} />
                <Box title="Current" value={<span className="text-base">{res.current.label}</span>} sub={res.current.feasible ? "meets every constraint" : "breaks a constraint"} tone={res.current.feasible ? "success" : "danger"} />
                <Box title="Best for this objective" value={<span className="text-base">{res.best?.label ?? "None feasible"}</span>} sub={res.best ? `score ${res.best.score.toFixed(2)}` : "see limiting factors"} tone={res.best ? "success" : "danger"} />
              </div>
              {res.limiting_factors.length > 0 && (
                <div className="rounded-lg border border-destructive/30 bg-destructive/8 p-3 text-sm">
                  <div className="mb-1 flex items-center gap-1.5 font-medium text-destructive"><TriangleAlert className="size-4" /> No configuration satisfies every constraint</div>
                  <ul className="list-disc space-y-0.5 pl-5 text-muted-foreground">{res.limiting_factors.map((x: string) => <li key={x}>{x}</li>)}</ul>
                </div>
              )}
              <Panel title="Cost, quality and the Pareto frontier" subtitle="Each point is a configuration. The dashed line joins configurations no other beats on both cost and quality.">
                <Chart ariaLabel="Configurations by cost per success and quality" option={scatter} height={300} />
              </Panel>
              <Panel title="Every configuration against the constraints" subtitle={res.method}>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[900px] text-sm">
                    <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-2 font-normal">Configuration</th><th className="pb-2 font-normal">Success (95% CI)</th><th className="pb-2 font-normal">Quality</th><th className="pb-2 font-normal">Cost / success</th><th className="pb-2 font-normal">P95</th><th className="pb-2 font-normal">Tasks</th><th className="pb-2 font-normal">Constraints</th><th className="pb-2 font-normal">Score</th></tr></thead>
                    <tbody className="divide-y align-top">
                      {res.candidates.map((x: any) => (
                        <tr key={x.key} className={cn(x.key === res.current.key && "bg-secondary/40")}>
                          <td className="py-2 pr-2"><div className="font-medium">{x.label}</div><div className="text-xs text-muted-foreground">{ARCH_NAMES[x.architecture] ?? x.architecture} · {x.provider_key}</div><div className="mt-1 flex flex-wrap gap-1">{x.key === res.current.key && <Pill>current</Pill>}{x.pareto && <Pill tone="primary">Pareto</Pill>}{x.metrics.insufficient_sample && <Pill tone="warning">insufficient sample</Pill>}</div></td>
                          <td className="tabular py-2">{pct(x.metrics.success_rate)}<div className="text-xs text-muted-foreground">{x.metrics.success_rate_ci ? `${pct(x.metrics.success_rate_ci[0], 0)}–${pct(x.metrics.success_rate_ci[1], 0)}` : "—"}</div></td>
                          <td className="tabular py-2">{x.metrics.quality == null ? "—" : (x.metrics.quality * 100).toFixed(0)}</td>
                          <td className="tabular py-2">{x.metrics.cost_complete ? usd(x.metrics.cost_per_success) : "Unpriced"}</td>
                          <td className="tabular py-2">{secs(x.metrics.latency_p95_ms)}</td>
                          <td className="tabular py-2">{x.metrics.tasks}</td>
                          <td className="py-2"><div className="flex flex-col gap-1">{x.checks.length === 0 ? <span className="text-xs text-muted-foreground">none set</span> : x.checks.map((k: any) => <Pill key={k.constraint} tone={STATUS_TONE[k.status]} title={k.detail}>{k.status}: {k.label}</Pill>)}</div></td>
                          <td className="tabular py-2">{x.score.toFixed(2)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="mt-2 text-xs text-muted-foreground">meets: the 95% CI clears the limit · likely: only the point estimate does · fails: the point estimate breaks it · unknown: not measurable (for example, unpriced).</p>
              </Panel>
              <Panel title="Strategies considered" subtitle="Each strategy fires only when measured evidence supports it.">
                <ul className="space-y-1 text-sm">{res.strategies.map((s: any) => <li key={s.strategy} className="flex gap-2"><Pill tone={s.fired ? "success" : "muted"}>{s.fired ? "recommended" : "not now"}</Pill><span><b className="font-medium">{s.strategy}</b>{s.reason && <span className="text-muted-foreground"> · {s.reason}</span>}</span></li>)}</ul>
              </Panel>
            </>
          )}
          <Recommendations recs={recs.data} onChange={recs.refresh} />
        </div>
      </div>
    </div>
  );
}

function Box({ title, value, sub, tone }: { title: string; value: React.ReactNode; sub?: string; tone?: "success" | "danger" }) {
  return (
    <div className="rounded-xl border bg-card p-4">
      <div className="text-xs text-muted-foreground">{title}</div>
      <div className="tabular mt-1 font-heading text-xl font-semibold">{value}</div>
      {sub && <div className={cn("text-xs", tone === "success" ? "text-success" : tone === "danger" ? "text-destructive" : "text-muted-foreground")}>{sub}</div>}
    </div>
  );
}

function Recommendations({ recs, onChange }: { recs: any[] | null; onChange: () => void }) {
  const router = useRouter();
  if (!recs) return <Loading />;
  if (!recs.length) return <Empty title="No recommendations yet">Analyze to generate recommendations from your experiments.</Empty>;
  async function validate(id: number) {
    try {
      const e = await post<any>(`/api/recommendations/${id}/validate`, { repetitions: 1, split: "holdout" });
      toast.success("Validation experiment created as a draft. Check its estimate, then start it.");
      router.push(`/experiments/${e.id}`);
    } catch (err) {
      toast.error((err as ApiError).message);
    }
  }
  async function dismiss(id: number) {
    await post(`/api/recommendations/${id}/dismiss`);
    onChange();
  }
  return (
    <Panel title="Recommendations" subtitle="Evidence is measured; anything under 'Predicted' is a projection. Validate before adopting.">
      <div className="space-y-3">
        {recs.map((r) => (
          <article key={r.id} className="rounded-lg border p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h3 className="font-medium">{r.title}</h3>
                <p className="text-sm text-muted-foreground">{r.current_configuration} <span className="mx-1">→</span> <b className="text-foreground">{r.recommended_configuration}</b></p>
              </div>
              <div className="flex items-center gap-1.5">
                {r.data_source === "demo" && <SimulatedBadge />}
                <Pill tone={r.status === "validated" ? "success" : r.status === "rejected" ? "danger" : r.status === "validating" ? "info" : "muted"}>{r.status}</Pill>
                {r.status === "open" && r.data_source === "live" && (r.action?.type === "validate" || r.action?.type === "routing") && <Button size="xs" onClick={() => validate(r.id)}><FlaskConical /> Validate on holdout</Button>}
                {r.status === "open" && <Button size="icon-xs" variant="ghost" aria-label="Dismiss" onClick={() => dismiss(r.id)}><X /></Button>}
              </div>
            </div>
            <dl className="mt-3 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
              <Item k="Expected cost change" v={r.expected_cost_reduction_pct == null ? "—" : `${r.expected_cost_reduction_pct >= 0 ? "−" : "+"}${Math.abs(r.expected_cost_reduction_pct).toFixed(1)}% per success`} />
              <Item k="Quality impact" v={r.expected_quality_impact} />
              <Item k="Latency impact" v={r.expected_latency_impact} />
              <Item k="Sample size" v={`${r.sample_size}`} />
              <Item k="Uncertainty" v={r.uncertainty} />
              <Item k="Risks" v={r.risks} />
            </dl>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              <div className="rounded-md bg-background/50 p-2.5 text-xs">
                <div className="mb-1 flex items-center gap-1.5 font-medium">Evidence <Pill tone="success">measured</Pill></div>
                <p className="text-muted-foreground">{r.evidence?.why}</p>
                {r.evidence?.cost_change && <p className="mt-1 text-muted-foreground">{r.evidence.cost_change.method} Result: {r.evidence.cost_change.improvement_pct == null ? "—" : `${r.evidence.cost_change.improvement_pct.toFixed(1)}%`}{r.evidence.cost_change.ci ? ` (95% CI ${r.evidence.cost_change.ci[0].toFixed(1)}% to ${r.evidence.cost_change.ci[1].toFixed(1)}%)` : ""}.</p>}
                {r.evidence?.per_difficulty && <ul className="mt-1 space-y-0.5 text-muted-foreground">{Object.entries<any>(r.evidence.per_difficulty).map(([d, x]) => <li key={d}>{d}: {x.configuration}, {pct(x.success_rate, 0)} success on {x.tasks} tasks, {usd(x.cost_per_success)} per success</li>)}</ul>}
              </div>
              <div className="rounded-md bg-background/50 p-2.5 text-xs">
                <div className="mb-1 flex items-center gap-1.5 font-medium">Predicted <Pill tone="warning">projection</Pill></div>
                <p className="text-muted-foreground">{r.predicted?.note ?? "—"}</p>
                {r.predicted?.blended_cost_per_success != null && <p className="mt-1 text-muted-foreground">Blended cost per success: {usd(r.predicted.blended_cost_per_success)}.</p>}
              </div>
            </div>
            <p className="mt-2 text-xs"><span className="text-muted-foreground">Validation: </span>{r.validation_experiment}</p>
            {r.constraints_check?.rows?.length > 0 && <div className="mt-2 flex flex-wrap gap-1">{r.constraints_check.rows.map((k: any) => <Pill key={k.constraint} tone={STATUS_TONE[k.status]} title={k.detail}>{k.status}: {k.label}</Pill>)}</div>}
            {r.validation && (
              <div className={cn("mt-3 rounded-md border p-2.5 text-xs", r.validation.verdict === "validated" ? "border-success/40" : r.validation.verdict ? "border-destructive/40" : "")}>
                <b>Validation experiment</b> <Link className="text-primary hover:underline" href={`/experiments/${r.validation.experiment_id}`}>#{r.validation.experiment_id}</Link> · {r.validation.experiment_status}
                {r.validation.verdict && <> · <b>{r.validation.verdict}</b>: {r.validation.reason}{r.validation.insufficient_sample && " Fewer than 10 holdout tasks: indicative only."}</>}
              </div>
            )}
          </article>
        ))}
      </div>
    </Panel>
  );
}

function Item({ k, v }: { k: string; v: string }) {
  return <div><dt className="text-xs text-muted-foreground">{k}</dt><dd>{v}</dd></div>;
}
