"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { Bot, Eye, MessageSquareText, Pause, Play, RotateCcw } from "lucide-react";
import { AgentGraph, type AgentState } from "@/components/agent-graph";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { costLabel, Empty, ErrorNote, Field, inputCls, Loading, NativeSelect, Panel, Pill, SimulatedBadge, SourceBadge, Stat, StatusPill } from "@/components/ui-bits";
import { ApiError, post, type ArchSpec } from "@/lib/api";
import { ARCH_NAMES, label, num, secs, usd } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Trace = {
  agent_role: string; stage_index: number; step_index: number; status: string; model: string; depends_on: string[];
  input_messages: { role: string; content: string }[]; output: string; input_tokens: number; output_tokens: number;
  cached_input_tokens: number; reasoning_tokens: number; cost_usd: number | null; latency_ms: number; attempts: number;
  error: string | null; failure_type: string | null; attempt_log: any[]; started_offset_ms: number | null; finished_offset_ms: number | null;
};

const SOURCE_LABEL: Record<string, string> = {
  provider: "Provider error", runner: "Agent runner", grader: "Grader", judge: "LLM judge",
  communication: "Between agents", budget: "Budget rules", simulated: "Simulated",
};

function roleActivity(name: string) {
  if (["planner", "manager", "architect"].includes(name)) return "planning";
  if (name.includes("review") || name.includes("checker") || name === "tester") return "reviewing";
  return "executing";
}

/** Start and end of each step. Runs recorded before per-step timing existed get an approximation from stage order. */
function timeline(traces: Trace[]) {
  const exact = traces.every((t) => t.started_offset_ms != null && t.finished_offset_ms != null);
  if (exact) return { exact, rows: traces.map((t) => ({ t, start: t.started_offset_ms!, end: Math.max(t.finished_offset_ms!, t.started_offset_ms!) })) };
  const stageEnd: number[] = [];
  const rows = traces.map((t) => ({ t, start: 0, end: 0 }));
  const stages = [...new Set(traces.map((t) => t.stage_index))].sort((a, b) => a - b);
  let clock = 0;
  for (const s of stages) {
    const inStage = rows.filter((r) => r.t.stage_index === s);
    for (const r of inStage) { r.start = clock; r.end = clock + (r.t.latency_ms || 0); }
    clock = Math.max(clock, ...inStage.map((r) => r.end));
    stageEnd.push(clock);
  }
  return { exact, rows };
}

export function RunView({ id, compact = false }: { id: number; compact?: boolean }) {
  const { data, error, refresh } = useApi<any>(`/api/runs/${id}`);
  const [open, setOpen] = useState<number | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Loading label="Loading the run" />;
  const traces: Trace[] = data.traces;
  const demo = data.data_source === "demo";
  const primary = data.evaluations.find((v: any) => v.dimension === "primary");
  const cached = traces.reduce((a, t) => a + (t.cached_input_tokens || 0), 0);
  const reasoning = traces.reduce((a, t) => a + (t.reasoning_tokens || 0), 0);
  const selTrace = selected ? traces.find((t) => t.agent_role === selected) : null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill status={data.status} />
        {data.failure_type && <Pill tone="danger">{data.analysis?.label ?? label(data.failure_type)}</Pill>}
        {data.grading_confidence && <Pill>{label(data.grading_confidence)}</Pill>}
        {demo && <SimulatedBadge />}
        <SourceBadge system={data.source_system} />
        <span className="text-xs text-muted-foreground">
          {ARCH_NAMES[data.architecture] ?? data.architecture} · {data.model} · repetition {data.repetition} ·{" "}
          <Link className="text-primary hover:underline" href={`/experiments/${data.experiment.id}`}>{data.experiment.name}</Link>
          {data.experiment.replay_of_run && <> · replay of <Link className="text-primary hover:underline" href={`/traces/${data.experiment.replay_of_run}`}>run {data.experiment.replay_of_run}</Link></>}
        </span>
      </div>

      <div className={cn("grid gap-3 rounded-xl border bg-card p-4", compact ? "grid-cols-3" : "grid-cols-2 sm:grid-cols-3 lg:grid-cols-6")}>
        <Stat label="Latency" value={secs(data.latency_ms)} />
        <Stat label="Input tokens" value={num(data.input_tokens)} sub={cached ? `${num(cached)} cached` : undefined} />
        <Stat label="Output tokens" value={num(data.output_tokens)} sub={reasoning ? `${num(reasoning)} hidden reasoning` : undefined} />
        <Stat label="Cost" value={costLabel(data.cost_usd, data.cost_basis, (v) => usd(v))} sub={data.cost_basis === "subscription" ? (data.reported_cost_usd ? `not metered; tool reported ${usd(data.reported_cost_usd)} list price` : "not metered") : !data.cost_verified && data.cost_usd != null ? "unverified price" : undefined} />
        <Stat label="Retries" value={data.retries} />
        <Stat label="Quality" value={data.quality_score == null ? "—" : (data.quality_score * 100).toFixed(0)} />
      </div>

      {(data.grading_confidence === "grading_failed" || (data.task.eval_method === "judge" && data.evaluations.length > 0)) && data.data_source === "live" && <RegradeBar id={data.id} broken={data.grading_confidence === "grading_failed"} onDone={refresh} />}
      {data.analysis && <Classification run={data} onExplained={refresh} />}
      {data.data_source === "imported" && <ImportedFacts run={data} />}
      {data.data_source === "live" && <ReplayBar run={data} />}

      {traces.length > 0 && data.spec && <Playback spec={data.spec} traces={traces} selected={selected} onSelect={setSelected} compact={compact} />}

      {selTrace && (
        <Panel title={`${data.spec?.roles.find((r: any) => r.name === selTrace.agent_role)?.title ?? label(selTrace.agent_role)}`} subtitle="Selected agent" actions={<Button size="xs" variant="ghost" onClick={() => setSelected(null)}>Close</Button>}>
          <StepBody t={selTrace} spec={data.spec} />
        </Panel>
      )}

      {traces.length > 0 && <Timeline traces={traces} spec={data.spec} onSelect={setSelected} />}

      <Panel title="Agent steps" subtitle="Inputs, outputs, tokens, cost and retry history for each agent, in the order they ran.">
        {traces.length === 0 ? <p className="text-sm text-muted-foreground">No agent steps were recorded for this run.</p> : (
          <ul className="space-y-1.5">
            {traces.map((t, i) => (
              <li key={i} className={cn("rounded-md border", t.status === "failed" && "border-destructive/40")}>
                <button className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-sm" onClick={() => setOpen(open === i ? null : i)} aria-expanded={open === i}>
                  <span><span className="mr-2 text-xs text-muted-foreground">stage {t.stage_index + 1}</span>{data.spec?.roles.find((r: any) => r.name === t.agent_role)?.title ?? label(t.agent_role)}</span>
                  <span className="tabular flex items-center gap-3 text-xs text-muted-foreground">
                    {secs(t.latency_ms)} · {num(t.input_tokens + t.output_tokens)} tok{t.cost_usd ? ` · ${usd(t.cost_usd)}` : ""}{t.attempts > 1 ? ` · ${t.attempts} attempts` : ""}
                    <StatusPill status={t.status === "completed" ? "succeeded" : t.status} />
                  </span>
                </button>
                {open === i && <div className="border-t p-3"><StepBody t={t} spec={data.spec} /></div>}
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <div className={cn("grid gap-4", !compact && "lg:grid-cols-2")}>
        <Panel title="Evaluation" subtitle={data.task.eval_method ? `Method: ${label(data.task.eval_method)}` : undefined}>
          {data.evaluations.length === 0 ? <p className="text-sm text-muted-foreground">Not graded: the run failed before producing a final answer.</p> : (
            <>
              <ul className="space-y-1 text-xs">
                {data.evaluations.map((v: any, i: number) => (
                  <li key={i} className="flex items-center justify-between gap-2 rounded bg-background/50 px-2 py-1.5">
                    <span>{label(v.method)} · {label(v.dimension)}{v.evaluator_model && <span className="text-muted-foreground"> ({v.evaluator_model})</span>}</span>
                    <span className="tabular">{v.score == null ? "n/a" : v.dimension === "primary" || v.method === "semantic" ? v.score.toFixed(2) : `${v.score}/5`}{v.passed != null && (v.passed ? " ✓" : " ✗")}</span>
                  </li>
                ))}
              </ul>
              {primary?.details && <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap rounded-md bg-background/50 p-2 font-mono text-xs text-muted-foreground">{JSON.stringify(primary.details, null, 2)}</pre>}
            </>
          )}
        </Panel>
        <Panel title="Task and final answer">
          <h3 className="mb-1 text-xs font-medium text-muted-foreground">Task</h3>
          <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded-md bg-background/50 p-2 font-mono text-xs">{data.task.description}</pre>
          {data.task.acceptance_criteria && <><h3 className="mb-1 mt-3 text-xs font-medium text-muted-foreground">Acceptance criteria</h3><p className="text-xs">{data.task.acceptance_criteria}</p></>}
          <h3 className="mb-1 mt-3 text-xs font-medium text-muted-foreground">Final answer</h3>
          <pre className="max-h-60 overflow-auto whitespace-pre-wrap rounded-md bg-background/50 p-2 font-mono text-xs">{data.final_output || "(none)"}</pre>
        </Panel>
      </div>
    </div>
  );
}

function Classification({ run, onExplained }: { run: any; onExplained: () => void }) {
  const a = run.analysis;
  const [busy, setBusy] = useState(false);
  const demo = run.data_source === "demo";
  async function explain() {
    setBusy(true);
    try {
      const r = await post<any>(`/api/runs/${run.id}/explain`);
      toast.success(`Explanation written by ${r.ai_model}${r.ai_cost_usd ? ` for ${usd(r.ai_cost_usd)}` : ""}`);
      onExplained();
    } catch (e) {
      toast.error((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Panel title={`Why it failed: ${a.label}`} subtitle={`Where: ${a.location || "—"} · detected by: ${SOURCE_LABEL[a.source] ?? a.source}`}>
      <div className="grid gap-4 lg:grid-cols-3">
        <div>
          <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium"><Eye className="size-3.5" /> Observed <Pill tone="success">from recorded data</Pill></div>
          <ul className="space-y-1.5 text-[13px]">
            {a.observed.map((o: string, i: number) => <li key={i} className="rounded bg-background/50 px-2 py-1.5 font-mono text-xs leading-relaxed">{o}</li>)}
          </ul>
        </div>
        <div>
          <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium"><Bot className="size-3.5" /> Probable cause <Pill tone="info">rule-based inference</Pill></div>
          <p className="text-[13px]">{a.probable_cause}</p>
          <div className="mb-1 mt-3 text-xs font-medium">Recommended corrective action</div>
          <p className="text-[13px] text-muted-foreground">{a.corrective_action}</p>
        </div>
        <div>
          <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium"><MessageSquareText className="size-3.5" /> AI explanation <span className="font-normal text-muted-foreground">· generated, can be wrong</span></div>
          {a.ai_explanation ? (
            <>
              <p className="whitespace-pre-wrap text-[13px]">{a.ai_explanation}</p>
              <p className="mt-2 text-xs text-muted-foreground">Written by {a.ai_model} from the evidence on this page{a.ai_cost_usd ? ` · ${usd(a.ai_cost_usd)}` : ""}.</p>
              {!demo && <Button size="xs" variant="ghost" className="mt-1" onClick={explain} disabled={busy}>Regenerate</Button>}
            </>
          ) : data_source_not_live(run) ? (
            <p className="text-sm text-muted-foreground">Not available for {run.data_source === "demo" ? "simulated" : "imported"} runs.</p>
          ) : (
            <>
              <p className="text-sm text-muted-foreground">Ask a model to read the trace and suggest a cause. It sees the same evidence shown here, and its answer stays separate from the rule-based analysis.</p>
              <Button size="sm" variant="outline" className="mt-2" onClick={explain} disabled={busy}><MessageSquareText /> {busy ? "Writing…" : "Explain with AI"}</Button>
              <p className="mt-1 text-xs text-muted-foreground">A paid call, usually under $0.01, counted against the monthly cap.</p>
            </>
          )}
        </div>
      </div>
    </Panel>
  );
}

function data_source_not_live(run: any) {
  return run.data_source !== "live";
}

function ImportedFacts({ run }: { run: any }) {
  const x = run.extra ?? {};
  const rows: [string, React.ReactNode][] = x.source === "LoLo" ? [
    ["Project", x.project], ["Experiment", `#${x.experiment_id}`], ["Decision", x.decision],
    [x.metric_name ? `Metric (${x.metric_name})` : "Metric", `${x.metric ?? "—"}${x.metric_unit ? ` ${x.metric_unit}` : ""} · best so far ${x.best_so_far ?? "—"}`],
    ["Checks", x.tests_total ? `${x.tests_passed} of ${x.tests_total} passing` : "—"], ["Commit", x.commit ?? "—"],
    ["Claude Code sessions", x.sessions ?? "—"], ["Files changed", (x.files_changed ?? []).length],
  ] : [
    ["Project", x.project], ["Job", x.job_id], ["Status", x.status], ["Attempts", x.attempts], ["Team size", x.size],
    ["Tasks on the board", x.task_count ?? "—"], ["Models", (x.models ?? []).join(", ") || "—"],
  ];
  return (
    <Panel title={`Imported from ${x.source ?? "another tool"}`} subtitle="Recorded by the source tool and read without changing it. Yardstick didn't run or grade this.">
      <dl className="grid grid-cols-2 gap-x-6 gap-y-1.5 text-sm sm:grid-cols-4">
        {rows.map(([k, v]) => <div key={k}><dt className="text-xs text-muted-foreground">{k}</dt><dd className="truncate">{v ?? "—"}</dd></div>)}
      </dl>
      <p className="mt-3 text-xs text-muted-foreground">Cost: subscription (not metered).{run.reported_cost_usd ? ` Claude Code printed a list-price equivalent of ${usd(run.reported_cost_usd)}, which isn't billed on a subscription and isn't counted as spend.` : ""} {x.token_note ?? ""}</p>
    </Panel>
  );
}

function RegradeBar({ id, broken, onDone }: { id: number; broken: boolean; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  async function go() {
    setBusy(true);
    try {
      const r = await post<any>(`/api/runs/${id}/regrade`);
      toast.success(r.grading_confidence === "grading_failed" ? "Grading failed again." : `Graded again: ${r.status}.`);
      onDone();
    } catch (e) {
      toast.error((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className={cn("flex flex-wrap items-center justify-between gap-2 rounded-xl border px-4 py-3", broken ? "border-warning/25 bg-warning/[0.04]" : "bg-card")}>
      <p className={cn("text-sm", !broken && "text-muted-foreground")}>{broken ? "The grader broke on this run, so it says nothing about the model and is left out of headline success and quality. Grade the stored answer again without re-running the agents." : "Graded by an LLM judge. You can grade the stored answer again, for example after changing the judge, without re-running the agents. A paid judge call."}</p>
      <Button size="sm" variant="outline" onClick={go} disabled={busy}><RotateCcw /> {busy ? "Grading…" : "Grade again"}</Button>
    </div>
  );
}

function ReplayBar({ run }: { run: any }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const configs = useApi<any[]>(open ? "/api/agent-configs" : null).data;
  const models = useApi<any[]>(open ? "/api/models" : null).data;
  const [cfg, setCfg] = useState<number>(run.agent_configuration_id);
  const [model, setModel] = useState(`${run.provider}::${run.model}`);
  const [maxTokens, setMaxTokens] = useState<number>(run.params?.max_tokens ?? 512);
  const [temperature, setTemperature] = useState<number>(run.params?.temperature ?? 0.2);
  const [retries, setRetries] = useState<number>(run.params?.max_retries ?? 2);
  const [busy, setBusy] = useState(false);
  const llms = (models ?? []).filter((m) => m.kind === "llm" && m.provider_key !== "demo-hosted");

  async function go() {
    setBusy(true);
    const [provider_key, model_id] = model.split("::");
    try {
      const exp = await post<any>(`/api/runs/${run.id}/replay`, { agent_configuration_id: cfg, provider_key, model_id, max_tokens: maxTokens, temperature, max_retries: retries });
      toast.success("Replay created as a draft. Check the estimate, then start it.");
      router.push(`/experiments/${exp.id}`);
    } catch (e) {
      toast.error((e as ApiError).message);
      setBusy(false);
    }
  }
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-card px-4 py-3">
        <p className="text-sm text-muted-foreground">Replay this task with a different architecture, model or inference settings. It runs as a new one-task experiment, with the usual estimate and budget checks.</p>
        <Button size="sm" variant="outline" onClick={() => setOpen(true)}><RotateCcw /> Replay with changes</Button>
      </div>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Replay {run.task_key}</DialogTitle>
            <DialogDescription>Change what you want to test. Unchanged settings stay as they were in run {run.id}.</DialogDescription>
          </DialogHeader>
          {!configs || !models ? <Loading /> : (
            <div className="grid gap-3">
              <Field label="Agent architecture">
                <NativeSelect value={cfg} onChange={(e) => setCfg(+e.target.value)}>
                  {configs.map((c) => <option key={c.id} value={c.id}>{c.name}{c.builtin ? "" : ` v${c.version}`} ({c.agents} agents)</option>)}
                </NativeSelect>
              </Field>
              <Field label="Model">
                <NativeSelect value={model} onChange={(e) => setModel(e.target.value)}>
                  {llms.map((m) => <option key={`${m.provider_key}::${m.model_id}`} value={`${m.provider_key}::${m.model_id}`}>{m.provider} · {m.model_id}{m.price == null && !m.is_local ? " (no price)" : ""}</option>)}
                </NativeSelect>
              </Field>
              <div className="grid grid-cols-3 gap-3">
                <Field label="Max tokens per call"><input type="number" min={16} max={8192} className={inputCls} value={maxTokens} onChange={(e) => setMaxTokens(+e.target.value)} /></Field>
                <Field label="Temperature"><input type="number" min={0} max={2} step={0.1} className={inputCls} value={temperature} onChange={(e) => setTemperature(+e.target.value)} /></Field>
                <Field label="Retries"><input type="number" min={0} max={5} className={inputCls} value={retries} onChange={(e) => setRetries(+e.target.value)} /></Field>
              </div>
            </div>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button onClick={go} disabled={busy || !configs}>{busy ? "Creating…" : "Create replay"}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function Playback({ spec, traces, selected, onSelect, compact }: { spec: ArchSpec; traces: Trace[]; selected: string | null; onSelect: (r: string) => void; compact: boolean }) {
  const tl = useMemo(() => timeline(traces), [traces]);
  const total = Math.max(1, ...tl.rows.map((r) => r.end));
  const [t, setT] = useState(total);
  const [playing, setPlaying] = useState(false);
  const raf = useRef<number | null>(null);

  useEffect(() => {
    if (!playing) return;
    const started = performance.now();
    const from = t >= total ? 0 : t;
    const speed = total / 6000; // whole run in about six seconds
    const tick = (now: number) => {
      const next = from + (now - started) * speed;
      if (next >= total) { setT(total); setPlaying(false); return; }
      setT(next);
      raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
    return () => { if (raf.current) cancelAnimationFrame(raf.current); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing]);

  const states: Record<string, AgentState> = {};
  const active = new Set<string>();
  for (const { t: tr, start, end } of tl.rows) {
    let status = "waiting";
    if (tr.status === "skipped" && t >= start) status = "skipped";
    else if (t >= end && t > 0) status = tr.status === "completed" ? "completed" : "failed";
    else if (t >= start) {
      status = tr.attempts > 1 && tr.attempt_log?.some((a: any) => a.started_ms != null && a.started_ms > start && t >= a.started_ms) ? "retrying" : roleActivity(tr.agent_role);
      for (const d of tr.depends_on ?? []) active.add(`${d}->${tr.agent_role}`);
    }
    states[tr.agent_role] = status === "waiting" ? { status } : {
      status, latency_ms: tr.latency_ms, input_tokens: tr.input_tokens, output_tokens: tr.output_tokens, cost_usd: tr.cost_usd, error: tr.error,
    };
  }
  return (
    <Panel title="Execution replay" subtitle={`Drag or play to watch the recorded run unfold. Click an agent for its inputs and outputs.${tl.exact ? "" : " Timing is approximate: this run was recorded before per-step timing."}`}>
      <AgentGraph spec={spec} states={states} live activeEdges={active} onSelect={onSelect} selected={selected} height={compact ? 260 : 340} />
      <div className="mt-3 flex items-center gap-3">
        <Button size="sm" variant="outline" onClick={() => setPlaying((p) => !p)} aria-label={playing ? "Pause replay" : "Play replay"}>{playing ? <Pause /> : <Play />}</Button>
        <input type="range" min={0} max={total} step={total / 300} value={t} onChange={(e) => { setPlaying(false); setT(+e.target.value); }} className="flex-1 accent-[var(--primary)]" aria-label="Replay position" />
        <span className="tabular w-24 text-right text-xs text-muted-foreground">{secs(t)} / {secs(total)}</span>
      </div>
    </Panel>
  );
}

function Timeline({ traces, spec, onSelect }: { traces: Trace[]; spec: ArchSpec | null; onSelect: (r: string) => void }) {
  const tl = timeline(traces);
  const total = Math.max(1, ...tl.rows.map((r) => r.end));
  const title = (r: string) => spec?.roles.find((x) => x.name === r)?.title ?? label(r);
  return (
    <Panel title="Execution timeline" subtitle={tl.exact ? "When each agent ran. Darker segments are separate attempts." : "Approximate: this run was recorded before per-step timing."}>
      <div className="space-y-1.5">
        {tl.rows.map(({ t, start, end }, i) => (
          <button key={i} onClick={() => onSelect(t.agent_role)} className="grid w-full grid-cols-[140px_minmax(0,1fr)_70px] items-center gap-3 text-left text-xs hover:opacity-90">
            <span className="truncate">{title(t.agent_role)}</span>
            <span className="relative h-5 rounded bg-secondary/50">
              <span
                className={cn("absolute top-0.5 bottom-0.5 rounded", t.status === "failed" ? "bg-destructive/70" : t.status === "skipped" ? "border border-dashed border-muted-foreground/40" : "bg-primary/60")}
                style={{ left: `${(start / total) * 100}%`, width: `${Math.max(0.6, ((end - start) / total) * 100)}%` }}
                title={`${secs(start)} → ${secs(end)}`}
              />
              {tl.exact && t.attempt_log?.filter((a) => a.started_ms != null && a.latency_ms != null).map((a, j) => (
                <span key={j} className="absolute top-1.5 bottom-1.5 rounded-sm bg-foreground/25" style={{ left: `${(a.started_ms / total) * 100}%`, width: `${Math.max(0.3, (a.latency_ms / total) * 100)}%` }} />
              ))}
            </span>
            <span className="tabular text-right text-muted-foreground">{secs(end - start)}</span>
          </button>
        ))}
        <div className="grid grid-cols-[140px_minmax(0,1fr)_70px] gap-3 text-xs text-muted-foreground"><span /><span className="flex justify-between"><span>0 s</span><span>{secs(total)}</span></span><span /></div>
      </div>
    </Panel>
  );
}

function StepBody({ t, spec }: { t: Trace; spec: ArchSpec | null }) {
  const title = (r: string) => spec?.roles.find((x) => x.name === r)?.title ?? label(r);
  return (
    <div className="space-y-3 text-xs">
      <div className="tabular flex flex-wrap gap-x-4 gap-y-1 text-muted-foreground">
        <span>Model: {t.model}</span><span>Status: {t.status}</span><span>Latency: {secs(t.latency_ms)}</span>
        <span>Tokens: {num(t.input_tokens)} in / {num(t.output_tokens)} out{t.reasoning_tokens ? ` (${num(t.reasoning_tokens)} reasoning)` : ""}{t.cached_input_tokens ? ` · ${num(t.cached_input_tokens)} cached` : ""}</span>
        <span>Cost: {t.cost_usd == null ? "not metered or unpriced" : usd(t.cost_usd)}</span>
        <span>Reads: {t.depends_on?.length ? t.depends_on.map(title).join(", ") : "the task only"}</span>
      </div>
      {t.error && <p className="rounded bg-destructive/8 p-2 text-destructive">{t.error}</p>}
      {t.attempt_log?.length > 0 && (
        <div>
          <div className="mb-1 font-medium text-muted-foreground">Retry history</div>
          <table className="w-full text-xs">
            <thead className="text-left text-muted-foreground"><tr><th className="font-normal">Attempt</th><th className="font-normal">Started</th><th className="font-normal">Outcome</th><th className="font-normal">Tokens</th><th className="font-normal">Detail</th></tr></thead>
            <tbody className="divide-y">
              {t.attempt_log.map((a, i) => (
                <tr key={i}>
                  <td className="py-1">{a.skipped ? "—" : a.attempt}</td>
                  <td className="tabular py-1">{a.started_ms != null ? secs(a.started_ms) : "—"}</td>
                  <td className="py-1">{a.skipped ? "skipped" : a.outcome === "ok" ? "answered" : a.outcome === "empty" ? "empty reply" : label(a.failure_type)}</td>
                  <td className="tabular py-1">{a.output_tokens != null ? `${num(a.input_tokens)} / ${num(a.output_tokens)}` : "—"}</td>
                  <td className="py-1 text-muted-foreground">{a.reason ?? a.error ?? (a.finish_reason === "length" ? "hit the output limit" : a.finish_reason ?? "")}{a.retried ? " · retried" : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {t.input_messages?.map((m, j) => (
        <div key={j}><div className="mb-0.5 text-muted-foreground">{m.role} input</div><pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-background/50 p-2 font-mono text-xs">{m.content}</pre></div>
      ))}
      <div><div className="mb-0.5 text-muted-foreground">output</div><pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded bg-background/50 p-2 font-mono text-xs">{t.output || "(empty)"}</pre></div>
    </div>
  );
}

export function EmptyTraces() {
  return <Empty title="No runs match">Try clearing the filters, or switch between demo and live data.</Empty>;
}
