"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Loader2, Plus, RefreshCw, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EstimateView } from "@/components/estimate-view";
import { ErrorNote, Field, NativeSelect, PageHeader, Panel, Pill, inputCls } from "@/components/ui-bits";
import { ApiError, post, type Estimate } from "@/lib/api";
import { label, usd } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Arm = { agent_configuration_id: number; provider_key: string; model_id: string; is_baseline: boolean };
const METRICS = [
  ["success_rate", "Success rate"], ["quality", "Quality score"], ["cost_per_success", "Cost per successful task"],
  ["latency", "Execution time"], ["tokens", "Token consumption"], ["failure_rate", "Failure rate"], ["retry_rate", "Retry rate"],
] as const;

export default function NewExperimentPage() {
  const router = useRouter();
  const datasets = useApi<any[]>("/api/datasets").data;
  const configs = useApi<any[]>("/api/agent-configs").data;
  const mode = useApi<any>("/api/mode").data;
  const models = useApi<any[]>("/api/models");
  const providers = useApi<any[]>("/api/providers").data;

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [hypothesis, setHypothesis] = useState("");
  const [datasetId, setDatasetId] = useState<number | null>(null);
  const [taskMode, setTaskMode] = useState<"split" | "pick">("pick");
  const [split, setSplit] = useState<"dev" | "holdout">("dev");
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [arms, setArms] = useState<Arm[]>([]);
  const [reps, setReps] = useState(1);
  const [concurrency, setConcurrency] = useState(1);
  const [maxCost, setMaxCost] = useState<string>("");
  const [maxTime, setMaxTime] = useState(1800);
  const [qualityThreshold, setQualityThreshold] = useState(0.6);
  const [temperature, setTemperature] = useState(0.2);
  const [maxTokens, setMaxTokens] = useState(400);
  const [randomize, setRandomize] = useState(true);
  const [useJudge, setUseJudge] = useState(true);
  const [constraints, setConstraints] = useState({ min_success_rate: "0.8", min_quality: "", max_cost_per_success_usd: "", max_p95_latency_s: "" });
  const [metrics, setMetrics] = useState<Set<string>>(new Set(METRICS.map((m) => m[0])));
  const [estimate, setEstimate] = useState<Estimate | null>(null);
  // The exact form the shown estimate was computed for. Start is only enabled when it is the current form.
  const [estimateFor, setEstimateFor] = useState<string | null>(null);
  const [estError, setEstError] = useState<ApiError | null>(null);
  const [estimating, setEstimating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [confirm, setConfirm] = useState<{ id: number; est: Estimate } | null>(null);

  const tasks = useApi<any[]>(datasetId ? `/api/datasets/${datasetId}/tasks` : null).data;

  useEffect(() => {
    if (datasets?.length && datasetId === null) setDatasetId(datasets[0].id);
  }, [datasets, datasetId]);

  // Default arms once configs and the live provider are known.
  const liveProvider = mode?.default_provider ?? "lmstudio";
  const llms = (models.data ?? []).filter((m) => m.kind === "llm");
  const providerModels = (p: string) => llms.filter((m) => m.provider_key === p).map((m) => m.model_id);
  useEffect(() => {
    if (!configs || !mode || arms.length) return;
    const by = Object.fromEntries(configs.filter((c) => c.builtin).map((c) => [c.architecture, c.id]));
    const model = mode.default_model ?? providerModels(liveProvider)[0] ?? "";
    // Hosted models like deepseek-flash spend output tokens on hidden reasoning first, so they need headroom.
    setMaxTokens(liveProvider === "lmstudio" ? 400 : 2000);
    setArms([
      { agent_configuration_id: by.single, provider_key: liveProvider, model_id: model, is_baseline: true },
      { agent_configuration_id: by.eight, provider_key: liveProvider, model_id: model, is_baseline: false },
    ]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [configs, mode]);

  // Default task pick: a few quick, deterministic tasks so a first local run finishes in minutes.
  useEffect(() => {
    if (!tasks || picked.size) return;
    const quick = tasks.filter((t) => ["MR-02", "LOG-02", "PM-01"].includes(t.task_key)).map((t) => t.id);
    setPicked(new Set(quick.length ? quick : tasks.slice(0, 3).map((t) => t.id)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tasks]);

  const body = useMemo(() => {
    if (!datasetId || !arms.length || arms.some((a) => !a.model_id)) return null;
    const num_ = (v: string) => (v === "" ? null : Number(v));
    return {
      name: name || "Untitled experiment",
      description, hypothesis,
      dataset_id: datasetId,
      arms,
      task_ids: taskMode === "pick" ? [...picked] : null,
      split,
      repetitions: reps,
      concurrency,
      max_cost_usd: num_(maxCost),
      quality_threshold: qualityThreshold,
      max_time_s: maxTime,
      randomize,
      use_judge: useJudge,
      params: { temperature, max_tokens: maxTokens },
      constraints: {
        min_success_rate: num_(constraints.min_success_rate),
        min_quality: num_(constraints.min_quality),
        max_cost_per_success_usd: num_(constraints.max_cost_per_success_usd),
        max_p95_latency_s: num_(constraints.max_p95_latency_s),
      },
      metrics: [...metrics],
    };
  }, [name, description, hypothesis, datasetId, arms, taskMode, picked, split, reps, concurrency, maxCost, qualityThreshold, maxTime, randomize, useJudge, temperature, maxTokens, constraints, metrics]);

  const bodyKey = useMemo(() => (body ? JSON.stringify(body) : null), [body]);
  const noTasks = taskMode === "pick" && picked.size === 0;

  useEffect(() => {
    if (!body || noTasks) {
      setEstimate(null);
      setEstimateFor(null);
      setEstimating(false);
      return;
    }
    // A response that arrives after the form changed again is ignored, so an older estimate can't
    // replace the one for the current form.
    let current = true;
    const key = JSON.stringify(body);
    setEstimating(true);
    const t = setTimeout(async () => {
      try {
        const est = await post<Estimate>("/api/experiments/estimate", body);
        if (!current) return;
        setEstimate(est);
        setEstimateFor(key);
        setEstError(null);
      } catch (e) {
        if (!current) return;
        setEstError(e as ApiError);
        setEstimate(null);
        setEstimateFor(null);
      } finally {
        if (current) setEstimating(false);
      }
    }, 400);
    return () => {
      current = false;
      clearTimeout(t);
    };
  }, [body, noTasks]);

  const estimateCurrent = !!estimate && estimateFor === bodyKey && !estimating && !estError;

  async function submit(start: boolean) {
    if (!body) return;
    if (!name.trim()) {
      toast.error("Give the experiment a name first.");
      return;
    }
    setSubmitting(true);
    try {
      const exp = await post<any>("/api/experiments", body);
      if (!start) {
        toast.success("Saved as a draft");
        router.push(`/experiments/${exp.id}`);
        return;
      }
      await startExperiment(exp.id, false);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  async function startExperiment(id: number, confirmed: boolean) {
    try {
      await post(`/api/experiments/${id}/start`, { confirm: confirmed });
      toast.success("Experiment started");
      router.push(`/experiments/${id}`);
    } catch (e) {
      const err = e as ApiError;
      const d = err.detail as any;
      if (err.status === 409 && d?.needs_confirmation) {
        setConfirm({ id, est: d.estimate });
      } else {
        toast.error(err.message + (d?.reasons ? ": " + d.reasons.join(" ") : ""));
        router.push(`/experiments/${id}`);
      }
    }
  }

  const byCat = useMemo(() => {
    const g: Record<string, any[]> = {};
    for (const t of tasks ?? []) (g[t.category] ??= []).push(t);
    return g;
  }, [tasks]);

  const builtinCfg = (configs ?? []);
  const setArm = (i: number, patch: Partial<Arm>) => setArms(arms.map((a, j) => (j === i ? { ...a, ...patch } : patch.is_baseline ? { ...a, is_baseline: false } : a)));

  async function discover(p: string) {
    try {
      await post(`/api/providers/${p}/discover`);
      await models.refresh();
      toast.success("Model list refreshed");
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  return (
    <div>
      <PageHeader title="New experiment" description="Compare configurations on the same tasks, with repetitions, randomized order and a cost estimate before anything runs." />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-4">
          <Panel title="1. What are you testing?">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Name" htmlFor="name"><input id="name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="Does an eight-agent team beat one agent?" /></Field>
              <Field label="Description" htmlFor="desc"><input id="desc" className={inputCls} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Optional" /></Field>
              <div className="sm:col-span-2">
                <Field label="Business hypothesis" htmlFor="hyp" hint="What you expect, stated so the results can prove it wrong.">
                  <textarea id="hyp" rows={2} className={cn(inputCls, "h-auto py-1.5")} value={hypothesis} onChange={(e) => setHypothesis(e.target.value)} placeholder="More agents raise the success rate, but cost per successful task rises faster." />
                </Field>
              </div>
            </div>
          </Panel>

          <Panel title="2. Tasks" subtitle="Every configuration runs exactly the same tasks.">
            <div className="flex flex-wrap items-end gap-3">
              <Field label="Dataset">
                <NativeSelect value={datasetId ?? ""} onChange={(e) => { setDatasetId(Number(e.target.value)); setPicked(new Set()); }} className="w-72">
                  {datasets?.map((d) => <option key={d.id} value={d.id}>{d.name} v{d.version} ({d.tasks} tasks)</option>)}
                </NativeSelect>
              </Field>
              <div className="inline-flex rounded-lg border p-0.5 text-xs">
                {(["pick", "split"] as const).map((m) => (
                  <button key={m} onClick={() => setTaskMode(m)} className={cn("rounded-md px-2.5 py-1", taskMode === m ? "bg-secondary" : "text-muted-foreground")}>
                    {m === "pick" ? "Pick tasks" : "Whole split"}
                  </button>
                ))}
              </div>
              {taskMode === "split" && (
                <NativeSelect value={split} onChange={(e) => setSplit(e.target.value as any)} className="w-48" aria-label="Split">
                  <option value="dev">Development tasks</option>
                  <option value="holdout">Holdout tasks</option>
                </NativeSelect>
              )}
            </div>
            {taskMode === "pick" && (
              <div className="mt-3 max-h-72 space-y-3 overflow-y-auto pr-1">
                {Object.entries(byCat).map(([cat, ts]) => (
                  <div key={cat}>
                    <div className="mb-1 text-xs font-medium text-muted-foreground">{label(cat)}</div>
                    <div className="grid gap-1 sm:grid-cols-2">
                      {ts.map((t) => (
                        <label key={t.id} className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1 text-sm hover:bg-secondary/60">
                          <input type="checkbox" className="accent-[var(--primary)]" checked={picked.has(t.id)} onChange={(e) => {
                            const n = new Set(picked);
                            if (e.target.checked) n.add(t.id); else n.delete(t.id);
                            setPicked(n);
                          }} />
                          <span className="font-mono text-xs text-muted-foreground">{t.task_key}</span>
                          <span className="truncate">{t.name}</span>
                          <span className="ml-auto flex gap-1">
                            {t.split === "holdout" && <Pill tone="info">holdout</Pill>}
                            {!t.deterministic && <Pill tone="warning" title="Graded by an LLM judge">judge</Pill>}
                          </span>
                        </label>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
            <p className="mt-2 text-xs text-muted-foreground">{taskMode === "pick" ? `${picked.size} tasks selected.` : `All ${split} tasks.`}</p>
          </Panel>

          <Panel title="3. Configurations" subtitle="Each arm is an agent architecture plus a model. One arm is the baseline."
            actions={<Button size="sm" variant="outline" onClick={() => setArms([...arms, { ...(arms[0] ?? { agent_configuration_id: builtinCfg[0]?.id, provider_key: liveProvider, model_id: mode?.default_local_model ?? "" }), is_baseline: false }])} disabled={arms.length >= 8}><Plus /> Add arm</Button>}>
            <div className="space-y-2">
              {arms.map((a, i) => {
                const pModels = providerModels(a.provider_key);
                return (
                  <div key={i} className="grid items-end gap-2 rounded-lg border bg-elevated/30 p-2 sm:grid-cols-[1.2fr_1fr_1.4fr_auto_auto]">
                    <Field label="Agents">
                      <NativeSelect value={a.agent_configuration_id} onChange={(e) => setArm(i, { agent_configuration_id: Number(e.target.value) })}>
                        {builtinCfg.map((c) => <option key={c.id} value={c.id}>{c.name}{c.builtin ? "" : ` v${c.version}`} ({c.agents})</option>)}
                      </NativeSelect>
                    </Field>
                    <Field label="Provider">
                      <NativeSelect value={a.provider_key} onChange={(e) => setArm(i, { provider_key: e.target.value, model_id: providerModels(e.target.value)[0] ?? "" })}>
                        {(providers ?? [{ key: "lmstudio", name: "LM Studio" }]).map((p: any) => (
                          <option key={p.key} value={p.key} disabled={p.credentials === false}>{p.name}{p.credentials === false ? " (no key)" : ""}</option>
                        ))}
                      </NativeSelect>
                    </Field>
                    <Field label="Model">
                      <div className="flex gap-1">
                        <NativeSelect value={a.model_id} onChange={(e) => setArm(i, { model_id: e.target.value })}>
                          {!pModels.includes(a.model_id) && <option value={a.model_id}>{a.model_id || "Discover models first"}</option>}
                          {pModels.map((m) => <option key={m} value={m}>{m}</option>)}
                        </NativeSelect>
                        <Button size="icon" variant="ghost" onClick={() => discover(a.provider_key)} aria-label="Refresh model list" title="Refresh model list"><RefreshCw /></Button>
                      </div>
                    </Field>
                    <label className="flex h-8 items-center gap-1.5 text-xs">
                      <input type="radio" name="baseline" checked={a.is_baseline} onChange={() => setArm(i, { is_baseline: true })} className="accent-[var(--primary)]" /> Baseline
                    </label>
                    <Button size="icon" variant="ghost" onClick={() => setArms(arms.filter((_, j) => j !== i))} disabled={arms.length <= 1} aria-label="Remove arm"><Trash2 /></Button>
                  </div>
                );
              })}
            </div>
          </Panel>

          <Panel title="4. Run settings">
            <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-4">
              <Field label="Repetitions" hint="Runs each task more than once to average out randomness."><input type="number" min={1} max={20} className={inputCls} value={reps} onChange={(e) => setReps(Math.max(1, +e.target.value))} /></Field>
              <Field label="Concurrency" hint="Runs at once. Local models are timed as one at a time."><input type="number" min={1} max={16} className={inputCls} value={concurrency} onChange={(e) => setConcurrency(Math.max(1, +e.target.value))} /></Field>
              <Field label="Max spend ($)" hint="Blank uses the experiment cap from Settings."><input type="number" min={0} step="0.1" className={inputCls} value={maxCost} onChange={(e) => setMaxCost(e.target.value)} placeholder="Cap" /></Field>
              <Field label="Max time per run (s)"><input type="number" min={30} className={inputCls} value={maxTime} onChange={(e) => setMaxTime(+e.target.value)} /></Field>
              <Field label="Temperature"><input type="number" min={0} max={2} step="0.1" className={inputCls} value={temperature} onChange={(e) => setTemperature(+e.target.value)} /></Field>
              <Field label="Max tokens per agent call" hint="Reasoning models use part of this before answering."><input type="number" min={16} max={8192} className={inputCls} value={maxTokens} onChange={(e) => setMaxTokens(+e.target.value)} /></Field>
              <Field label="Quality threshold" hint="0 to 1."><input type="number" min={0} max={1} step="0.05" className={inputCls} value={qualityThreshold} onChange={(e) => setQualityThreshold(+e.target.value)} /></Field>
              <div className="flex flex-col justify-center gap-2 text-sm">
                <label className="flex items-center gap-2"><input type="checkbox" className="accent-[var(--primary)]" checked={randomize} onChange={(e) => setRandomize(e.target.checked)} /> Randomize order</label>
                <label className="flex items-center gap-2"><input type="checkbox" className="accent-[var(--primary)]" checked={useJudge} onChange={(e) => setUseJudge(e.target.checked)} /> Use LLM judge</label>
              </div>
            </div>
          </Panel>

          <Panel title="5. Business constraints and metrics" subtitle="Constraints are checked against results and shown on the comparison.">
            <div className="grid gap-3 sm:grid-cols-4">
              <Field label="Min success rate (0–1)"><input className={inputCls} value={constraints.min_success_rate} onChange={(e) => setConstraints({ ...constraints, min_success_rate: e.target.value })} /></Field>
              <Field label="Min quality (0–1)"><input className={inputCls} value={constraints.min_quality} onChange={(e) => setConstraints({ ...constraints, min_quality: e.target.value })} placeholder="None" /></Field>
              <Field label="Max cost / success ($)"><input className={inputCls} value={constraints.max_cost_per_success_usd} onChange={(e) => setConstraints({ ...constraints, max_cost_per_success_usd: e.target.value })} placeholder="None" /></Field>
              <Field label="Max P95 latency (s)"><input className={inputCls} value={constraints.max_p95_latency_s} onChange={(e) => setConstraints({ ...constraints, max_p95_latency_s: e.target.value })} placeholder="None" /></Field>
            </div>
            <div className="mt-3 flex flex-wrap gap-x-4 gap-y-2 text-sm">
              {METRICS.map(([k, l]) => (
                <label key={k} className="flex items-center gap-1.5">
                  <input type="checkbox" className="accent-[var(--primary)]" checked={metrics.has(k)} onChange={(e) => {
                    const n = new Set(metrics);
                    if (e.target.checked) n.add(k); else n.delete(k);
                    setMetrics(n);
                  }} /> {l}
                </label>
              ))}
            </div>
          </Panel>
        </div>

        <aside className="lg:sticky lg:top-6 lg:self-start">
          <Panel title="Before it runs" subtitle="Estimated from task sizes and this machine's measured model speed.">
            {estimating && !estimate && <div className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="size-4 animate-spin" /> Estimating…</div>}
            <ErrorNote error={estError} />
            {estimate && <EstimateView e={estimate} />}
            <div className="mt-4 flex flex-col gap-2">
              {noTasks && <p className="text-xs text-warning">Pick at least one task, or switch to the whole split.</p>}
              {estimating && estimate && <p className="text-xs text-muted-foreground">Updating the estimate for your changes…</p>}
              <Button onClick={() => submit(true)} disabled={!body || noTasks || submitting || !estimateCurrent || estimate?.decision === "blocked" || !mode?.live_available}>
                {submitting ? <Loader2 className="animate-spin" /> : null} Create and start
              </Button>
              <Button variant="outline" onClick={() => submit(false)} disabled={!body || noTasks || submitting}>Save as draft</Button>
              {mode && !mode.live_available && <p className="text-xs text-warning">No live provider is reachable. Start LM Studio, add a provider key, or set a custom endpoint in Settings.</p>}
            </div>
          </Panel>
        </aside>
      </div>

      <Dialog open={!!confirm} onOpenChange={(o) => !o && setConfirm(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Confirm a paid run</DialogTitle>
            <DialogDescription>
              This experiment is estimated at {usd(confirm?.est.cost_usd)}, above your {usd(confirm?.est.caps.confirm_threshold_usd)} confirmation threshold. It will stop automatically if it reaches the {usd(confirm?.est.caps.experiment_cap_usd)} experiment cap.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => { const id = confirm!.id; setConfirm(null); router.push(`/experiments/${id}`); }}>Not now</Button>
            <Button onClick={() => { const id = confirm!.id; setConfirm(null); startExperiment(id, true); }}>Run it</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
