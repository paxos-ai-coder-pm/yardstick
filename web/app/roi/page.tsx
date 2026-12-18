"use client";

import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { RotateCcw, Save, TriangleAlert } from "lucide-react";
import { useAppState } from "@/components/app-state";
import { base, Chart, useChartTheme } from "@/components/chart";
import { Button } from "@/components/ui/button";
import { Empty, ErrorNote, Field, inputCls, Loading, NativeSelect, PageHeader, Panel, Pill, SimulatedBadge } from "@/components/ui-bits";
import { ApiError, post } from "@/lib/api";
import { num, pct, usd } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Assumption = { key: string; label: string; value: number | null; default: number | null; unit: string; description: string; min: number; max: number; step: number; source: string };

const GROUPS: { title: string; keys: string[] }[] = [
  { title: "Volume and pricing", keys: ["monthly_volume", "price_multiplier"] },
  { title: "Workload per task", keys: ["input_tokens_per_task", "output_tokens_per_task", "agents", "success_rate"] },
  { title: "People", keys: ["human_hourly_cost", "manual_minutes_per_task", "review_share", "review_minutes_per_task", "rework_minutes_per_failure"] },
  { title: "Evaluation and infrastructure", keys: ["eval_share", "infrastructure_monthly"] },
  { title: "Local hardware", keys: ["hardware_cost", "electricity_per_kwh", "gpu_power_watts", "gpu_utilization"] },
  { title: "Investment", keys: ["implementation_cost", "horizon_months"] },
];

const KIND_TONE: Record<string, "success" | "info" | "primary" | "muted"> = { measured: "success", estimated: "info", projected: "primary", assumption: "muted" };

function useDebounced<T>(v: T, ms: number) {
  const [d, setD] = useState(v);
  useEffect(() => {
    const t = setTimeout(() => setD(v), ms);
    return () => clearTimeout(t);
  }, [v, ms]);
  return d;
}

export default function RoiPage() {
  const { source } = useAppState();
  const exps = useApi<any[]>(`/api/finance/experiments?source=${source}`);
  const meta = useApi<any>("/api/finance/assumptions").data;
  const scenarios = useApi<any[]>("/api/finance/scenarios");
  const [expId, setExpId] = useState<number | null>(null);
  const [cand, setCand] = useState<number | null>(null);
  const [baseline, setBaseline] = useState<string>("");
  const [values, setValues] = useState<Record<string, number | null>>({});
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");

  const exp = exps.data?.find((e) => e.id === expId);
  useEffect(() => {
    if (!exps.data?.length) return;
    if (!exps.data.some((e) => e.id === expId)) {
      const first = exps.data.find((e) => e.arms.length > 1) ?? exps.data[0];
      pickExperiment(first);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [exps.data]);
  useEffect(() => {
    if (meta && Object.keys(values).length === 0) setValues(Object.fromEntries(meta.assumptions.map((a: Assumption) => [a.key, a.default])));
  }, [meta, values]);

  function pickCandidate(id: number) {
    setCand(id);
    if (baseline === String(id)) {
      // The old baseline is now the candidate: compare with the experiment's baseline, or another arm.
      const b = exp?.arms.find((a: any) => a.is_baseline && a.id !== id) ?? exp?.arms.find((a: any) => a.id !== id);
      setBaseline(b ? String(b.id) : "manual");
    }
  }

  function pickExperiment(e: any) {
    setExpId(e.id);
    const b = e.arms.find((a: any) => a.is_baseline) ?? e.arms[0];
    const c = e.arms.find((a: any) => a.id !== b.id) ?? b;
    setCand(c.id);
    setBaseline(c.id === b.id ? "manual" : String(b.id));
  }

  // Never send a configuration compared with itself (the select hides it, so it would look like "Manual").
  const body = useMemo(() => expId && cand && baseline !== String(cand) ? { experiment_id: expId, candidate_arm_id: cand, baseline_arm_id: baseline === "manual" || !baseline ? null : Number(baseline), assumptions: values } : null, [expId, cand, baseline, values]);
  const debounced = useDebounced(body, 300);
  useEffect(() => {
    if (!debounced || Object.keys(debounced.assumptions).length === 0) return;
    let live = true;
    setBusy(true);
    post<any>("/api/finance/model", debounced)
      .then((r) => { if (live) { setResult(r); setError(null); } })
      .catch((e) => { if (live) setError(e as ApiError); })
      .finally(() => { if (live) setBusy(false); });
    return () => { live = false; };
  }, [debounced]);

  async function save() {
    if (!body || !name.trim()) return;
    try {
      await post("/api/finance/scenarios", { ...body, name: name.trim() });
      toast.success("Scenario saved. Use it when you generate a report.");
      setName("");
      scenarios.refresh();
    } catch (e) {
      toast.error((e as ApiError).message);
    }
  }
  function load(id: string) {
    const s = scenarios.data?.find((x) => x.id === Number(id));
    if (!s || !exps.data) return;
    const e = exps.data.find((x) => x.id === s.experiment_id);
    if (!e) { toast.error("That scenario's experiment isn't in the current data source."); return; }
    setExpId(e.id);
    setCand(s.candidate_arm_id);
    setBaseline(s.baseline_arm_id ? String(s.baseline_arm_id) : "manual");
    setValues({ ...Object.fromEntries(meta.assumptions.map((a: Assumption) => [a.key, a.default])), ...s.assumptions });
  }

  return (
    <div>
      <PageHeader title="ROI calculator" description="What a configuration would cost and save at your volume. Unit costs are measured in an experiment; everything else is an assumption you can change, and every figure says which it is." showSource />
      {exps.data && exps.data.length === 0 ? (
        <Empty title="No experiment with graded runs">The calculator uses measured costs and success rates, so run an experiment first{source === "live" ? ", or switch to demo data" : ""}.</Empty>
      ) : !exps.data || !meta ? <Loading /> : (
        <>
          <div className="mb-4 grid gap-3 rounded-xl border bg-card p-4 md:grid-cols-[2fr_1.4fr_1.4fr_1.4fr]">
            <Field label="Experiment (source of measurements)">
              <NativeSelect value={expId ?? ""} onChange={(e) => { const x = exps.data!.find((y) => y.id === +e.target.value); if (x) pickExperiment(x); }}>
                {exps.data.map((e) => <option key={e.id} value={e.id}>{e.name} ({e.runs} runs)</option>)}
              </NativeSelect>
            </Field>
            <Field label="Candidate configuration">
              <NativeSelect value={cand ?? ""} onChange={(e) => pickCandidate(+e.target.value)}>
                {exp?.arms.map((a: any) => <option key={a.id} value={a.id}>{a.label}</option>)}
              </NativeSelect>
            </Field>
            <Field label="Compare against">
              <NativeSelect value={baseline} onChange={(e) => setBaseline(e.target.value)}>
                <option value="manual">Manual process (no AI)</option>
                {exp?.arms.filter((a: any) => a.id !== cand).map((a: any) => <option key={a.id} value={a.id}>{a.label}{a.is_baseline ? " (baseline)" : ""}</option>)}
              </NativeSelect>
            </Field>
            <Field label="Saved scenarios">
              <NativeSelect value="" onChange={(e) => load(e.target.value)}>
                <option value="">{scenarios.data?.length ? "Load a scenario…" : "None saved yet"}</option>
                {scenarios.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </NativeSelect>
            </Field>
          </div>

          <div className="grid gap-4 xl:grid-cols-[360px_minmax(0,1fr)]">
            <div className="space-y-4">
              <Panel title="Assumptions" subtitle="Blank workload fields use the measured value." actions={<Button size="xs" variant="ghost" onClick={() => setValues(Object.fromEntries(meta.assumptions.map((a: Assumption) => [a.key, a.default])))}><RotateCcw /> Defaults</Button>}>
                <div className="space-y-5">
                  {GROUPS.map((g) => (
                    <div key={g.title}>
                      <div className="mb-2 text-xs font-medium text-muted-foreground">{g.title}</div>
                      <div className="space-y-3">
                        {g.keys.map((k) => {
                          const a: Assumption = meta.assumptions.find((x: Assumption) => x.key === k);
                          const measured = measuredValue(k, result);
                          return <AssumptionInput key={k} a={a} value={values[k] ?? null} measured={measured} disabled={k === "manual_minutes_per_task" && baseline !== "manual"} onChange={(v) => setValues((s) => ({ ...s, [k]: v }))} />;
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              </Panel>
              <Panel title="Save this scenario">
                <div className="flex gap-2">
                  <input className={inputCls} placeholder="Scenario name" value={name} onChange={(e) => setName(e.target.value)} aria-label="Scenario name" />
                  <Button size="sm" onClick={save} disabled={!name.trim()}><Save /> Save</Button>
                </div>
              </Panel>
            </div>

            <div className={cn("min-w-0 space-y-4 transition-opacity", busy && "opacity-70")}>
              <ErrorNote error={error} />
              {!result ? <Loading label="Calculating" /> : <Results r={result} />}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function measuredValue(k: string, r: any): number | null {
  if (!r) return null;
  const c = r.candidate;
  return ({ input_tokens_per_task: c.input_tokens, output_tokens_per_task: c.output_tokens, agents: c.agents, success_rate: c.success_rate } as Record<string, number | null>)[k] ?? null;
}

function AssumptionInput({ a, value, measured, onChange, disabled }: { a: Assumption; value: number | null; measured: number | null; onChange: (v: number | null) => void; disabled?: boolean }) {
  const blankable = a.default === null;
  const shown = value ?? measured ?? a.min;
  const id = `as-${a.key}`;
  return (
    <div className={cn(disabled && "opacity-50")}>
      <div className="flex items-baseline justify-between gap-2">
        <label htmlFor={id} className="text-xs font-medium" title={a.description}>{a.label}</label>
        <span className="text-xs text-muted-foreground">{a.unit}</span>
      </div>
      <div className="mt-1 flex items-center gap-2">
        <input type="range" min={a.min} max={a.max} step={a.step} value={Math.min(a.max, Math.max(a.min, shown))} disabled={disabled}
          onChange={(e) => onChange(+e.target.value)} className="flex-1 accent-[var(--primary)]" aria-label={`${a.label} slider`} />
        <input id={id} type="number" min={a.min} max={a.max} step={a.step} disabled={disabled} className={cn(inputCls, "h-7 w-24 text-right tabular")}
          value={value ?? ""} placeholder={measured != null ? String(+measured.toFixed(a.step < 1 ? 2 : 0)) : ""}
          onChange={(e) => onChange(e.target.value === "" ? (blankable ? null : a.default) : +e.target.value)} />
      </div>
      <p className="mt-0.5 text-xs text-muted-foreground">
        {blankable && value === null ? <>Measured: {measured == null ? "—" : a.key === "success_rate" ? pct(measured) : num(Math.round(measured))}</> : a.description}
        {blankable && value !== null && <button className="ml-1 text-primary hover:underline" onClick={() => onChange(null)}>use measured</button>}
      </p>
    </div>
  );
}

function money(v: number | null | undefined, d = 0) {
  return v == null ? "Not defined" : usd(v, d);
}

function Kpi({ title, value, kind, reason, sub, tone }: { title: string; value: string; kind: string; reason?: string; sub?: string; tone?: "success" | "danger" }) {
  return (
    <div className="rounded-xl border bg-card p-4">
      <div className="flex items-start justify-between gap-2"><span className="text-xs text-muted-foreground">{title}</span><Pill tone={KIND_TONE[kind]}>{kind}</Pill></div>
      <div className={cn("tabular mt-1 font-mono text-xl font-medium", tone === "success" && "text-success", tone === "danger" && "text-destructive")}>{value}</div>
      {(reason || sub) && <div className="mt-0.5 text-xs text-muted-foreground">{reason ?? sub}</div>}
    </div>
  );
}

const PART_LABEL: Record<string, string> = { api: "API fees", evaluation: "Evaluation", human_review: "Human review", failure_handling: "Failure handling", electricity: "Electricity", manual_labor: "Manual labor", infrastructure: "Infrastructure" };

function Results({ r }: { r: any }) {
  const t = useChartTheme();
  const res = r.result;
  const k = r.kinds;
  const vol = r.assumptions.find((a: any) => a.key === "monthly_volume").value;
  const horizon = r.assumptions.find((a: any) => a.key === "horizon_months").value;
  const save = res.monthly_savings;
  const b = t ? base(t) : null;

  const parts = (p: any, fixed: number) => Object.fromEntries(Object.entries(PART_LABEL).map(([key]) => [key, key === "infrastructure" ? fixed : (p[key] ?? 0) * vol]));
  const infra = r.assumptions.find((a: any) => a.key === "infrastructure_monthly").value;
  const bp = parts(res.parts_baseline, 0), cp = parts(res.parts_candidate, infra);
  const used = Object.keys(PART_LABEL).filter((key) => bp[key] || cp[key]);
  const opexOpt = t && b ? {
    ...b, legend: { ...b.legendStyle, top: 0 }, grid: { ...b.grid, top: 34 },
    tooltip: { ...b.tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: number) => usd(v, 0) },
    xAxis: { ...b.xAxis, type: "value", axisLabel: { ...b.xAxis.axisLabel, formatter: (v: number) => usd(v, 0) } },
    yAxis: { ...b.yAxis, type: "category", data: ["Candidate", "Baseline"] },
    series: used.map((key) => ({ name: PART_LABEL[key], type: "bar", stack: "o", barMaxWidth: 28, data: [cp[key], bp[key]] })),
  } : null;

  const mc = r.monte_carlo;
  const mcOpt = t && b && mc.available && mc.monthly_savings ? {
    ...b, grid: { ...b.grid, top: 12 },
    tooltip: { ...b.tooltip, trigger: "axis", axisPointer: { type: "shadow" }, formatter: (ps: any) => { const x = mc.monthly_savings.histogram[ps[0].dataIndex]; return `${usd(x.from, 0)} to ${usd(x.to, 0)}<br/>${x.count} draws`; } },
    xAxis: { ...b.xAxis, type: "category", data: mc.monthly_savings.histogram.map((x: any) => usd((x.from + x.to) / 2, 0)) },
    yAxis: { ...b.yAxis, type: "value", minInterval: 1 },
    series: [{ type: "bar", barCategoryGap: "8%", data: mc.monthly_savings.histogram.map((x: any) => ({ value: x.count, itemStyle: { color: (x.from + x.to) / 2 >= 0 ? t.success : t.danger } })) }],
  } : null;

  const sens = r.sensitivity.filter((x: any) => x.savings_delta_low != null).slice(0, 10).reverse();
  const tornado = t && b && sens.length ? {
    ...b, legend: { ...b.legendStyle, top: 0 }, grid: { ...b.grid, top: 30 },
    tooltip: { ...b.tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: number) => usd(v, 0) },
    xAxis: { ...b.xAxis, type: "value", axisLabel: { ...b.xAxis.axisLabel, formatter: (v: number) => usd(v, 0) } },
    yAxis: { ...b.yAxis, type: "category", data: sens.map((x: any) => x.label) },
    series: [
      { name: "Low value", type: "bar", stack: "s", barMaxWidth: 16, data: sens.map((x: any) => x.savings_delta_low), itemStyle: { color: t.muted, opacity: 0.55 } },
      { name: "High value", type: "bar", stack: "s", barMaxWidth: 16, data: sens.map((x: any) => x.savings_delta_high), itemStyle: { color: t.series[0] } },
    ],
  } : null;

  const ms = (key: string) => res[key];
  return (
    <>
      {(r.warnings.length > 0 || r.experiment.data_source === "demo") && (
        <div className="space-y-1 rounded-lg border border-warning/25 bg-warning/[0.04] px-3 py-2 text-sm text-warning">
          {r.experiment.data_source === "demo" && <SimulatedBadge className="mr-1" />}
          {r.warnings.map((w: string, i: number) => <div key={i} className="flex gap-1.5"><TriangleAlert className="mt-0.5 size-3.5 shrink-0" /> {w}</div>)}
        </div>
      )}
      <p className="text-sm text-muted-foreground"><b className="text-foreground">{r.candidate.label}</b> compared with <b className="text-foreground">{r.baseline.label}</b> at {num(vol)} tasks a month.</p>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Kpi title="Monthly savings" value={money(save)} kind={k.monthly_savings} tone={save == null ? undefined : save >= 0 ? "success" : "danger"} sub={res.cost_reduction_pct != null ? `${res.cost_reduction_pct.toFixed(1)}% lower operating cost` : undefined} reason={res.reasons.cost_reduction_pct} />
        <Kpi title="Annual savings" value={money(res.annual_savings)} kind={k.annual_savings} tone={save == null ? undefined : save >= 0 ? "success" : "danger"} />
        <Kpi title={`Return on investment (${horizon} mo)`} value={res.roi_pct == null ? "Not defined" : `${res.roi_pct.toLocaleString("en-US", { maximumFractionDigits: 0 })}%`} kind={k.roi_pct} reason={res.reasons.roi_pct} />
        <Kpi title="Payback period" value={res.payback_months == null ? "Never" : res.payback_months < 0.1 ? "Immediate" : `${res.payback_months.toFixed(1)} months`} kind={k.payback_months} reason={res.reasons.payback_months} />
        <Kpi title="Monthly operating cost" value={money(ms("monthly_opex_candidate"))} kind={k.monthly_opex_candidate} sub={`Baseline ${money(ms("monthly_opex_baseline"))}`} />
        <Kpi title="Annual operating cost" value={money(ms("annual_opex_candidate"))} kind={k.annual_opex_candidate} sub={`Baseline ${money(ms("annual_opex_baseline"))}`} />
        <Kpi title="Break-even volume" value={res.break_even_volume == null ? "None" : `${num(Math.ceil(res.break_even_volume))} / month`} kind={k.break_even_volume} reason={res.reasons.break_even_volume} />
        <Kpi title={`Total cost of ownership (${horizon} mo)`} value={money(ms("tco_candidate"))} kind={k.tco_candidate} sub={`Baseline ${money(ms("tco_baseline"))}`} />
        <Kpi title="Cost per attempt (API)" value={usd(res.cost_per_attempt, 4)} kind={k.cost_per_attempt} />
        <Kpi title="Cost per successful task (API)" value={res.cost_per_success == null ? "Not defined" : usd(res.cost_per_success, 4)} kind={k.cost_per_success} reason={res.reasons.cost_per_success} />
        <Kpi title="Investment" value={money(res.investment)} kind="assumption" sub="Implementation + hardware, counted once" />
        <Kpi title="Candidate success rate" value={pct(res.parts_candidate.success_rate)} kind={r.assumptions.find((a: any) => a.key === "success_rate").value == null ? "measured" : "assumption"} sub={r.candidate.success_rate_ci ? `95% CI ${pct(r.candidate.success_rate_ci[0], 0)}–${pct(r.candidate.success_rate_ci[1], 0)}` : undefined} />
      </div>

      <Panel title="Monthly operating cost by component" subtitle="Per-task costs × volume, plus fixed infrastructure. Hardware is investment, not operating cost, so it isn't counted twice.">
        <Chart ariaLabel="Monthly operating cost by component for candidate and baseline" option={opexOpt} height={170} />
      </Panel>

      <div className="grid gap-4 2xl:grid-cols-2">
        <Panel title="Scenarios">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-2 font-normal">Scenario</th><th className="pb-2 font-normal">Monthly savings</th><th className="pb-2 font-normal">Annual</th><th className="pb-2 font-normal">ROI</th><th className="pb-2 font-normal">Payback</th></tr></thead>
            <tbody className="divide-y">
              {(["conservative", "base", "optimistic"] as const).map((w) => {
                const s = r.scenarios[w];
                return (
                  <tr key={w} title={r.scenario_rules[w]}>
                    <td className="py-2 capitalize">{w}</td>
                    <td className={cn("tabular py-2", s.monthly_savings != null && (s.monthly_savings >= 0 ? "text-success" : "text-destructive"))}>{money(s.monthly_savings)}</td>
                    <td className="tabular py-2">{money(s.annual_savings)}</td>
                    <td className="tabular py-2">{s.roi_pct == null ? "—" : `${s.roi_pct.toLocaleString("en-US", { maximumFractionDigits: 0 })}%`}</td>
                    <td className="tabular py-2">{s.payback_months == null ? "never" : `${s.payback_months.toFixed(1)} mo`}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <ul className="mt-3 space-y-1 text-xs text-muted-foreground">
            {Object.entries(r.scenario_rules).map(([w, rule]) => <li key={w}><span className="capitalize text-foreground">{w}:</span> {rule as string}</li>)}
          </ul>
        </Panel>
        <Panel title="Scale analysis" subtitle="The same assumptions at other volumes. Projections.">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-2 font-normal">Tasks / month</th><th className="pb-2 font-normal">Candidate cost</th><th className="pb-2 font-normal">Baseline cost</th><th className="pb-2 font-normal">Monthly savings</th><th className="pb-2 font-normal">Payback</th></tr></thead>
            <tbody className="divide-y">
              {r.scale.map((s: any) => (
                <tr key={s.volume}>
                  <td className="tabular py-2">{s.volume.toLocaleString("en-US")}</td>
                  <td className="tabular py-2">{money(s.monthly_opex_candidate)}</td>
                  <td className="tabular py-2">{money(s.monthly_opex_baseline)}</td>
                  <td className={cn("tabular py-2", s.monthly_savings != null && (s.monthly_savings >= 0 ? "text-success" : "text-destructive"))}>{money(s.monthly_savings)}</td>
                  <td className="tabular py-2">{s.payback_months == null ? "never" : `${s.payback_months.toFixed(1)} mo`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      </div>

      <div className="grid gap-4 2xl:grid-cols-2">
        <Panel title="Monte Carlo simulation" subtitle={mc.available ? mc.method : mc.reason}>
          {mc.available && mc.monthly_savings && (
            <>
              <div className="mb-2 grid grid-cols-4 gap-2 text-sm">
                <div><div className="text-xs text-muted-foreground">P5</div><div className="tabular font-medium">{usd(mc.monthly_savings.p5, 0)}</div></div>
                <div><div className="text-xs text-muted-foreground">Median</div><div className="tabular font-medium">{usd(mc.monthly_savings.p50, 0)}</div></div>
                <div><div className="text-xs text-muted-foreground">P95</div><div className="tabular font-medium">{usd(mc.monthly_savings.p95, 0)}</div></div>
                <div><div className="text-xs text-muted-foreground">P(savings &gt; 0)</div><div className="tabular font-medium">{pct(mc.prob_positive_savings, 0)}</div></div>
              </div>
              <Chart ariaLabel="Distribution of simulated monthly savings" option={mcOpt} height={200} />
            </>
          )}
        </Panel>
        <Panel title="Sensitivity analysis" subtitle={r.sensitivity_method}>
          {tornado ? <Chart ariaLabel="Change in monthly savings when each assumption moves" option={tornado} height={Math.max(200, sens.length * 28 + 40)} /> : <p className="text-sm text-muted-foreground">Not available: a cost is not defined.</p>}
        </Panel>
      </div>

      <Panel title="Measured inputs" subtitle={`From experiment "${r.experiment.name}". These are the only figures that aren't assumptions.`}>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-2 font-normal">Measure</th><th className="pb-2 font-normal">Candidate</th><th className="pb-2 font-normal">Baseline</th></tr></thead>
            <tbody className="divide-y">
              {[
                ["Graded attempts", (m: any) => m.attempts],
                ["Success rate (95% CI)", (m: any) => `${pct(m.success_rate)}${m.success_rate_ci ? ` (${pct(m.success_rate_ci[0], 0)}–${pct(m.success_rate_ci[1], 0)})` : ""}`],
                ["API cost per attempt", (m: any) => usd(m.cost_per_attempt, 5)],
                ["Input / output tokens per attempt", (m: any) => `${num(Math.round(m.input_tokens))} / ${num(Math.round(m.output_tokens))}`],
                ["Cached / reasoning tokens per attempt", (m: any) => `${num(Math.round(m.cached_tokens))} / ${num(Math.round(m.reasoning_tokens))}`],
                ["Judge cost per attempt", (m: any) => usd(m.judge_cost_per_attempt, 5)],
                ["Median latency", (m: any) => (m.latency_s == null ? "—" : `${m.latency_s.toFixed(1)} s`)],
                ["Price (in / out per M tokens)", (m: any) => (m.local ? "local, no API fee" : m.price_in == null ? "no price" : `${usd(m.price_in)} / ${usd(m.price_out)}${m.price_verified ? "" : " (unverified)"}`)],
              ].map(([l, f]: any) => (
                <tr key={l}><td className="py-1.5 text-muted-foreground">{l}</td><td className="tabular py-1.5">{f(r.candidate)}</td><td className="tabular py-1.5">{r.baseline.manual ? (l === "API cost per attempt" ? `${usd(r.baseline.unit_cost, 2)} manual` : "—") : f(r.baseline)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <CostComponents c={r.candidate.components} />
      </Panel>

      <Panel title="Formulas">
        <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
          {Object.entries(r.formulas).map(([kk, v]) => <div key={kk}><dt className="font-medium">{kk}</dt><dd className="text-xs text-muted-foreground">{v as string}</dd></div>)}
        </dl>
      </Panel>
    </>
  );
}

function CostComponents({ c }: { c: any }) {
  if (!c) return null;
  const rows: [string, string, string][] = [
    ["Input tokens", num(c.input_tokens), "billed"],
    ["Output tokens (includes reasoning)", num(c.output_tokens), "billed"],
    ["Cached input tokens", num(c.cached_tokens), "of which, within input"],
    ["Reasoning tokens", num(c.reasoning_tokens), "of which, within output"],
    ["API requests", num(c.api_requests), "count"],
    ["Failed executions", c.failed_cost == null ? "not defined" : usd(c.failed_cost, 4), "of which, within API cost"],
    ["Retries", c.retry_cost == null ? "not recorded" : usd(c.retry_cost, 4), "of which, within API cost"],
    ["Agent communication", c.communication_cost == null ? "not defined" : `${usd(c.communication_cost, 4)} (${num(c.communication_tokens)} tok)`, "of which, estimated"],
    ["Evaluation (judge)", usd(c.judge_cost, 4), "separate from API cost"],
    ["Total API cost", c.total_api_cost == null ? "not defined" : usd(c.total_api_cost, 4), "sum of runs"],
  ];
  return (
    <div className="mt-4">
      <div className="mb-1 text-xs font-medium">Cost components of the candidate in the experiment</div>
      <p className="mb-2 text-xs text-muted-foreground">&quot;Of which&quot; rows are already inside the API cost and are never added to it again.</p>
      <table className="w-full text-sm">
        <tbody className="divide-y">
          {rows.map(([a, b, c2]) => <tr key={a}><td className="py-1 text-muted-foreground">{a}</td><td className="tabular py-1">{b}</td><td className="py-1 text-xs text-muted-foreground">{c2}</td></tr>)}
        </tbody>
      </table>
    </div>
  );
}
