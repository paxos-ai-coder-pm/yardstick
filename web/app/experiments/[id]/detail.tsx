"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { Archive, ArrowLeft, Copy, Download, Pause, Play, Square, X } from "lucide-react";
import { AgentGraph, type AgentState } from "@/components/agent-graph";
import { base, Chart, useChartTheme } from "@/components/chart";
import { EstimateView } from "@/components/estimate-view";
import { RunView } from "@/components/run-view";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { costLabel, Empty, ErrorNote, Loading, NativeSelect, PageHeader, Panel, Pill, SimulatedBadge, SourceBadge, Stat, StatusPill } from "@/components/ui-bits";
import { API_URL, ApiError, post, wsUrl, type ArchSpec, type Experiment, type RunMetrics } from "@/lib/api";
import { ARCH_NAMES, ciPct, date, label, num, pct, secs, usd } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const ACTIVE = ["running", "queued"];

export function ExperimentDetail({ id }: { id: number }) {
  const router = useRouter();
  const exp = useApi<Experiment>(`/api/experiments/${id}`);
  const isActive = !!exp.data && ACTIVE.includes(exp.data.status);
  const runs = useApi<any[]>(`/api/experiments/${id}/runs`, isActive ? 4000 : undefined);
  const cmp = useApi<any>(`/api/experiments/${id}/comparison`, isActive ? 8000 : undefined);
  const [tab, setTab] = useState<"live" | "compare" | "runs" | "bottlenecks">("live");
  const [inspect, setInspect] = useState<number | null>(null);
  const [confirm, setConfirm] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  // Stay connected for any live experiment, so a run that finished before this page loaded still shows up.
  const live = useLiveEvents(id, exp.data?.data_source === "live", () => { exp.refresh(); runs.refresh(); cmp.refresh(); });

  useEffect(() => {
    if (!isActive) return;
    const t = setInterval(exp.refresh, 4000);
    return () => clearInterval(t);
  }, [isActive, exp.refresh]);

  useEffect(() => {
    if (exp.data && !ACTIVE.includes(exp.data.status) && (runs.data?.length ?? 0) > 0 && tab === "live" && !live.current) setTab("compare");
    // only on first load
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [exp.data?.id]);

  if (exp.error) return <ErrorNote error={exp.error} />;
  if (!exp.data) return <Loading label="Loading the experiment" />;
  const e = exp.data;
  const counts = e.run_counts ?? {};
  const finished = Object.entries(counts).filter(([s]) => !["pending", "running"].includes(s)).reduce((a, [, n]) => a + n, 0);
  const total = e.total_runs ?? 0;
  const demo = e.data_source === "demo";

  async function act(action: string, body?: unknown) {
    setBusy(true);
    try {
      const r = await post<any>(`/api/experiments/${id}/${action}`, body ?? {});
      if (action === "duplicate") {
        toast.success("Copied as a new draft");
        router.push(`/experiments/${r.id}`);
        return;
      }
      if (action === "archive") toast.success(r.archived ? "Archived" : "Restored");
      await exp.refresh();
      runs.refresh();
    } catch (err) {
      const ae = err as ApiError;
      const d = ae.detail as any;
      if (ae.status === 409 && d?.needs_confirmation) setConfirm(d.estimate);
      else toast.error(ae.message + (d?.reasons ? ": " + d.reasons.join(" ") : ""));
      exp.refresh();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <Link href="/experiments" className="mb-3 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"><ArrowLeft className="size-3.5" /> Experiments</Link>
      <PageHeader
        title={e.name}
        description={e.hypothesis || e.description || undefined}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {demo && <SimulatedBadge />}
            <SourceBadge system={e.source_system} />
            <StatusPill status={e.status} />
            {e.status === "draft" && !demo && <Button size="sm" onClick={() => act("start")} disabled={busy}><Play /> Start</Button>}
            {ACTIVE.includes(e.status) && <Button size="sm" variant="outline" onClick={() => act("pause")} disabled={busy}><Pause /> Pause</Button>}
            {e.status === "paused" && <Button size="sm" onClick={() => act("resume")} disabled={busy}><Play /> Resume</Button>}
            {["draft", "queued", "running", "paused"].includes(e.status) && !demo && <Button size="sm" variant="outline" onClick={() => act("cancel")} disabled={busy}><Square /> Cancel</Button>}
            <Button size="sm" variant="outline" onClick={() => act("duplicate")} disabled={busy}><Copy /> Duplicate</Button>
            {!ACTIVE.includes(e.status) && <Button size="sm" variant="ghost" onClick={() => act("archive")} disabled={busy}><Archive /> {e.archived ? "Restore" : "Archive"}</Button>}
            <a className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[0.8rem] text-muted-foreground hover:text-foreground" href={`${API_URL}/api/experiments/${id}/export?format=json`}><Download className="size-3.5" /> JSON</a>
            <a className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[0.8rem] text-muted-foreground hover:text-foreground" href={`${API_URL}/api/experiments/${id}/export?format=csv`}><Download className="size-3.5" /> CSV</a>
          </div>
        }
      />
      {e.config?.replay_of_run && (
        <div className="mb-4 rounded-lg border bg-card px-3 py-2 text-sm">
          Replay of <Link className="text-primary hover:underline" href={`/traces/${e.config.replay_of_run}`}>run {e.config.replay_of_run}</Link>
          {e.config.replay_changes?.length ? <span className="text-muted-foreground"> with {e.config.replay_changes.join(", ")}.</span> : <span className="text-muted-foreground"> with the same configuration.</span>}
        </div>
      )}
      {e.status_note && <div className="mb-4 rounded-lg border border-warning/25 bg-warning/[0.04] px-3 py-2 text-sm text-warning">{e.status_note}</div>}

      <div className="mb-4 grid grid-cols-2 gap-4 rounded-xl border bg-card p-4 sm:grid-cols-3 lg:grid-cols-6">
        <Stat label="Progress" value={`${finished} / ${total || "—"}`} sub={<div className="mt-1 h-1.5 w-full overflow-hidden rounded bg-secondary"><div className="h-full origin-left bg-primary transition-transform duration-300 ease-[var(--ease)]" style={{ transform: `scaleX(${total ? finished / total : 0})` }} /></div>} />
        <Stat label="Succeeded" value={num(counts.succeeded ?? 0)} tone="success" />
        <Stat label="Failed" value={num((counts.failed ?? 0) + (counts.budget_exhausted ?? 0))} tone={(counts.failed ?? 0) ? "danger" : undefined} />
        <Stat label="Spent" value={usd(e.spent_usd ?? 0, 4)} sub={e.config?.max_cost_usd != null ? `limit ${usd(e.config.max_cost_usd)}` : undefined} />
        <Stat label="Repetitions" value={e.config?.repetitions ?? "—"} sub={`${e.config?.task_ids?.length ?? "?"} tasks · ${e.arms.length} arms`} />
        <Stat label="Created" value={<span className="text-sm">{date(e.created_at)}</span>} sub={e.dataset ?? undefined} />
      </div>

      {e.status === "draft" && e.estimate && (
        <Panel title="Pre-run estimate" className="mb-4 max-w-md"><EstimateView e={e.estimate} /></Panel>
      )}

      <div className="mb-4 inline-flex rounded-lg border bg-card p-0.5 text-sm" role="tablist">
        {([["live", "Live execution"], ["compare", "Comparison"], ["runs", `Runs (${runs.data?.length ?? 0})`], ["bottlenecks", "Bottlenecks"]] as const).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={cn("rounded-md px-3 py-1", tab === k ? "bg-secondary" : "text-muted-foreground hover:text-foreground")}>{l}</button>
        ))}
      </div>

      {tab === "live" && <LivePanel e={e} live={live} runs={runs.data ?? []} onInspect={setInspect} />}
      {tab === "compare" && <Comparison data={cmp.data} e={e} />}
      {tab === "runs" && <RunsTable runs={runs.data ?? []} onInspect={setInspect} />}
      {tab === "bottlenecks" && <Bottlenecks e={e} />}

      {inspect !== null && <RunInspector runId={inspect} onClose={() => setInspect(null)} />}

      <Dialog open={!!confirm} onOpenChange={(o) => !o && setConfirm(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Confirm a paid run</DialogTitle>
            <DialogDescription>Estimated at {usd(confirm?.cost_usd)}, above your {usd(confirm?.caps?.confirm_threshold_usd)} confirmation threshold.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirm(null)}>Not now</Button>
            <Button onClick={() => { setConfirm(null); act("start", { confirm: true }); }}>Run it</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

/* ---------------- live events ---------------- */

type LiveRun = { runId: number; arm?: string; task?: string; spec?: ArchSpec; agents: Record<string, AgentState>; status: string };

function useLiveEvents(id: number, active: boolean, onRunFinished: () => void) {
  const [current, setCurrent] = useState<LiveRun | null>(null);
  const [log, setLog] = useState<{ t: number; text: string; tone?: string }[]>([]);
  const [edges, setEdges] = useState<Set<string>>(new Set());
  const cb = useRef(onRunFinished);
  useEffect(() => {
    cb.current = onRunFinished;
  }, [onRunFinished]);

  useEffect(() => {
    if (!active) return;
    let ws: WebSocket | null = null;
    let closed = false;
    let retry: ReturnType<typeof setTimeout>;
    const runs: Record<number, LiveRun> = {};
    const push = (text: string, tone?: string) => setLog((l) => [{ t: Date.now(), text, tone }, ...l].slice(0, 80));

    function connect() {
      ws = new WebSocket(wsUrl(`/api/experiments/${id}/ws`));
      ws.onmessage = (m) => {
        const ev = JSON.parse(m.data);
        if (ev.type === "snapshot") {
          // Catch up on runs that started (or finished) before this page connected.
          const entries = Object.entries<any>(ev.runs ?? {}).sort(([a], [b]) => +a - +b);
          for (const [rid, r] of entries) {
            runs[+rid] = { runId: +rid, arm: r.arm, task: r.task, agents: r.agents ?? {}, status: r.status };
            push(`Started ${r.task} on ${r.arm}`);
            if (r.status !== "running") push(`Run ${rid} ${r.status}${r.result?.failure_type ? ` (${label(r.result.failure_type)})` : ""} · ${secs(r.result?.latency_ms)}`, r.result?.success ? "success" : "danger");
          }
          const latest = entries.find(([, r]) => r.status === "running") ?? entries[entries.length - 1];
          if (latest) setCurrent({ ...runs[+latest[0]] });
          return;
        }
        if (ev.type === "run_started") {
          runs[ev.run_id] = { runId: ev.run_id, arm: ev.arm, task: ev.task, spec: ev.spec, agents: {}, status: "running" };
          setCurrent({ ...runs[ev.run_id] });
          push(`Started ${ev.task} on ${ev.arm}`);
        } else if (ev.type === "agent_status" || ev.type === "agent_done") {
          const r = runs[ev.run_id];
          if (!r) return;
          r.agents = { ...r.agents, [ev.agent]: { ...r.agents[ev.agent], ...ev } };
          setCurrent((c) => (c && c.runId === ev.run_id ? { ...r } : c ?? { ...r }));
          if (ev.type === "agent_done") push(`${label(ev.agent)} ${ev.status} in ${secs(ev.latency_ms)}`, ev.status === "failed" ? "danger" : undefined);
          if (ev.status === "retrying") push(`${label(ev.agent)} retrying`, "warning");
        } else if (ev.type === "message") {
          const key = `${ev.from}->${ev.to}`;
          setEdges((s) => new Set(s).add(key));
          setTimeout(() => setEdges((s) => { const n = new Set(s); n.delete(key); return n; }), 2500);
        } else if (ev.type === "run_finished") {
          const r = runs[ev.run_id];
          if (r) { r.status = ev.status; setCurrent((c) => (c && c.runId === ev.run_id ? { ...r } : c)); }
          push(`Run ${ev.run_id} ${ev.status}${ev.failure_type ? ` (${label(ev.failure_type)})` : ""} · ${secs(ev.latency_ms)}`, ev.success ? "success" : "danger");
          cb.current();
        } else if (ev.type === "experiment_status") {
          push(`Experiment ${ev.status}`);
          cb.current();
        }
      };
      ws.onclose = () => { if (!closed) retry = setTimeout(connect, 2000); };
    }
    connect();
    return () => { closed = true; clearTimeout(retry); ws?.close(); };
  }, [id, active]);

  return { current, log, edges };
}

function LivePanel({ e, live, runs, onInspect }: { e: Experiment; live: ReturnType<typeof useLiveEvents>; runs: any[]; onInspect: (id: number) => void }) {
  const [selected, setSelected] = useState<string | null>(null);
  const lastDone = useMemo(() => [...runs].reverse().find((r) => ["succeeded", "failed"].includes(r.status)), [runs]);
  const finishedDetail = useApi<any>(!live.current && lastDone ? `/api/runs/${lastDone.id}` : null).data;

  const cur = live.current;
  const armSpec = (armLabel?: string) => e.arms.find((a) => a.label === armLabel)?.spec;
  let spec: ArchSpec | undefined = cur?.spec ?? armSpec(cur?.arm);
  let states: Record<string, AgentState> | undefined = cur?.agents;
  let caption = cur ? `${cur.task} · ${cur.arm}` : "";
  if (!cur && finishedDetail) {
    spec = armSpec(finishedDetail.arm);
    states = Object.fromEntries(finishedDetail.traces.map((t: any) => [t.agent_role, { status: t.status, latency_ms: t.latency_ms, input_tokens: t.input_tokens, output_tokens: t.output_tokens, cost_usd: t.cost_usd, error: t.error, output_preview: t.output?.slice(0, 400) }]));
    caption = `Last finished run: ${finishedDetail.task_key} · ${finishedDetail.arm}`;
  }
  spec ??= e.arms[e.arms.length - 1]?.spec;
  const sel = selected && states?.[selected];

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
      <Panel title="Agent execution graph" subtitle={caption || (ACTIVE.includes(e.status) ? "Waiting for the first run to start…" : "No runs yet")}
        actions={cur && <Button size="sm" variant="ghost" onClick={() => onInspect(cur.runId)}>Inspect run</Button>}>
        {spec ? (
          <AgentGraph spec={spec} states={states} live={!!cur} activeEdges={live.edges} onSelect={setSelected} selected={selected} height={380} />
        ) : <Empty title="No configuration to show" />}
        {sel && (
          <div className="mt-3 rounded-lg border bg-elevated/40 p-3 text-sm">
            <div className="flex items-center justify-between"><b>{label(selected!)}</b><button onClick={() => setSelected(null)} aria-label="Close"><X className="size-4 text-muted-foreground" /></button></div>
            <div className="tabular mt-1 flex flex-wrap gap-3 text-xs text-muted-foreground">
              <span>Status: {sel.status}</span><span>Latency: {secs(sel.latency_ms)}</span>
              <span>Tokens: {num((sel.input_tokens ?? 0) + (sel.output_tokens ?? 0))}</span><span>Cost: {usd(sel.cost_usd ?? 0)}</span>
              <span>Depends on: {spec?.roles.find((r) => r.name === selected)?.depends_on.map(label).join(", ") || "nothing"}</span>
            </div>
            {sel.error && <p className="mt-2 text-xs text-destructive">{sel.error}</p>}
            {sel.output_preview && <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-background/60 p-2 font-mono text-xs">{sel.output_preview}</pre>}
          </div>
        )}
      </Panel>
      <Panel title="Activity">
        {live.log.length === 0 ? (
          <p className="text-sm text-muted-foreground">{ACTIVE.includes(e.status) ? "Listening for events…" : "Events appear here while the experiment runs."}</p>
        ) : (
          <ul className="max-h-[420px] space-y-1.5 overflow-y-auto text-xs">
            {live.log.map((l, i) => (
              <li key={i} className={cn("flex gap-2", l.tone === "danger" && "text-destructive", l.tone === "success" && "text-success", l.tone === "warning" && "text-warning")}>
                <span className="tabular shrink-0 text-muted-foreground">{new Date(l.t).toLocaleTimeString()}</span><span>{l.text}</span>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}

/* ---------------- comparison ---------------- */

function Comparison({ data, e }: { data: any; e: Experiment }) {
  const t = useChartTheme();
  if (!data) return <Loading />;
  const arms: (RunMetrics & any)[] = data.arms;
  if (!arms.some((a) => a.attempted)) return <Empty title="No finished runs yet">Results appear as runs finish.</Empty>;
  const c = e.config?.constraints ?? {};
  const checks = (a: any) => [
    c.min_success_rate != null && { l: `Success ≥ ${pct(c.min_success_rate, 0)}`, ok: a.success_rate != null && a.success_rate >= c.min_success_rate },
    c.min_quality != null && { l: `Quality ≥ ${(c.min_quality * 100).toFixed(0)}`, ok: a.quality != null && a.quality >= c.min_quality },
    c.max_cost_per_success_usd != null && { l: `Cost/success ≤ ${usd(c.max_cost_per_success_usd)}`, ok: a.cost_per_success != null && a.cost_per_success <= c.max_cost_per_success_usd },
    c.max_p95_latency_s != null && { l: `P95 ≤ ${c.max_p95_latency_s}s`, ok: a.latency_p95_ms != null && a.latency_p95_ms / 1000 <= c.max_p95_latency_s },
  ].filter(Boolean) as { l: string; ok: boolean }[];

  const b = t ? base(t) : null;
  const option = t && b ? {
    ...b,
    grid: { ...b.grid, top: 16 },
    tooltip: { ...b.tooltip, trigger: "axis" },
    xAxis: { ...b.xAxis, type: "category", data: arms.map((a) => ARCH_NAMES[a.architecture] + "\n" + a.model) },
    yAxis: { ...b.yAxis, type: "value", max: 1, axisLabel: { ...b.yAxis.axisLabel, formatter: (v: number) => `${Math.round(v * 100)}%` } },
    series: [
      { name: "Success rate", type: "bar", barMaxWidth: 36, data: arms.map((a) => a.success_rate) },
      { name: "95% CI", type: "custom", renderItem: (_: any, api: any) => {
          const i = api.value(0); const lo = api.coord([i, api.value(1)]); const hi = api.coord([i, api.value(2)]);
          return { type: "group", children: [
            { type: "line", shape: { x1: lo[0], y1: lo[1], x2: hi[0], y2: hi[1] }, style: { stroke: t.fg, lineWidth: 1.2 } },
            { type: "line", shape: { x1: lo[0] - 5, y1: lo[1], x2: lo[0] + 5, y2: lo[1] }, style: { stroke: t.fg, lineWidth: 1.2 } },
            { type: "line", shape: { x1: hi[0] - 5, y1: hi[1], x2: hi[0] + 5, y2: hi[1] }, style: { stroke: t.fg, lineWidth: 1.2 } },
          ] };
        }, data: arms.map((a, i) => a.success_rate_ci ? [i, a.success_rate_ci[0], a.success_rate_ci[1]] : [i, null, null]), z: 10 },
    ],
  } : null;

  return (
    <div className="space-y-4">
      <Panel title="Configuration comparison" subtitle={data.method}>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] text-sm">
            <thead className="text-left text-xs text-muted-foreground">
              <tr>
                <th className="pb-2 font-normal">Configuration</th><th className="pb-2 font-normal">Success rate</th><th className="pb-2 font-normal">Quality</th>
                <th className="pb-2 font-normal">Cost / success</th><th className="pb-2 font-normal">P50 / P95</th><th className="pb-2 font-normal">Tokens</th>
                <th className="pb-2 font-normal">Failures</th><th className="pb-2 font-normal">Retries</th><th className="pb-2 font-normal">Constraints</th>
              </tr>
            </thead>
            <tbody className="divide-y align-top">
              {arms.map((a) => (
                <tr key={a.arm_id}>
                  <td className="py-2.5 pr-3">
                    <div className="font-medium">{ARCH_NAMES[a.architecture] ?? a.architecture}</div>
                    <div className="text-xs text-muted-foreground">{a.model}</div>
                    <div className="mt-1 flex gap-1">{a.is_baseline && <Pill tone="primary">baseline</Pill>}{a.insufficient_sample && <Pill tone="warning" title="Fewer than 10 tasks per arm. Treat differences as indicative only.">insufficient sample</Pill>}</div>
                  </td>
                  <td className="tabular py-2.5">{pct(a.success_rate)}<div className="text-xs text-muted-foreground">{ciPct(a.success_rate_ci) ?? "no CI"}</div>{a.vs_baseline && !a.is_baseline && a.vs_baseline.success_rate != null && <Delta v={a.vs_baseline.success_rate * 100} unit=" pts" />}</td>
                  <td className="tabular py-2.5">{a.quality == null ? "—" : (a.quality * 100).toFixed(0)}<div className="text-xs text-muted-foreground">{a.quality_ci ? `${(a.quality_ci[0] * 100).toFixed(0)}–${(a.quality_ci[1] * 100).toFixed(0)}` : ""}</div></td>
                  <td className="tabular py-2.5">{a.cost_complete ? usd(a.cost_per_success) : a.cost_basis === "subscription" ? "Subscription" : "Unpriced"}{a.cost_per_success_ci && <div className="text-xs text-muted-foreground">{usd(a.cost_per_success_ci[0])}–{usd(a.cost_per_success_ci[1])}</div>}{a.vs_baseline && !a.is_baseline && a.vs_baseline.cost_per_success_pct != null && <Delta v={a.vs_baseline.cost_per_success_pct} unit="%" invert />}</td>
                  <td className="tabular py-2.5">{secs(a.latency_p50_ms)} / {secs(a.latency_p95_ms)}{a.latency_p50_ci && <div className="text-xs text-muted-foreground">P50 {secs(a.latency_p50_ci[0])}–{secs(a.latency_p50_ci[1])}</div>}{a.vs_baseline && !a.is_baseline && a.vs_baseline.latency_p50_pct != null && <Delta v={a.vs_baseline.latency_p50_pct} unit="%" invert />}</td>
                  <td className="tabular py-2.5">{num(a.input_tokens + a.output_tokens)}</td>
                  <td className="tabular py-2.5">{pct(a.failure_rate, 0)}<div className="text-xs text-muted-foreground">{Object.entries(a.failures).map(([k, v]) => `${label(k)} ${v}`).join(", ")}</div></td>
                  <td className="tabular py-2.5">{pct(a.retry_rate, 0)}</td>
                  <td className="py-2.5"><div className="flex flex-col gap-1">{checks(a).map((ch) => <Pill key={ch.l} tone={ch.ok ? "success" : "danger"}>{ch.ok ? "✓" : "✗"} {ch.l}</Pill>)}</div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {arms.some((a) => a.low_confidence_runs > 0) && <p className="mt-3 text-xs text-muted-foreground">Runs graded by a local or self-judging model, or whose grading failed, are excluded from success and quality above, and counted in failures and cost.</p>}
      </Panel>
      {arms.some((a) => a.tests) && <TestsPanel arms={arms} />}
      <Panel title="Success rate with 95% confidence intervals"><Chart ariaLabel="Success rate by configuration with confidence intervals" option={option} height={280} /></Panel>
    </div>
  );
}

const VERDICT_TONE: Record<string, "success" | "muted" | "warning"> = { significant: "success", "not significant": "muted", "insufficient sample": "warning", "not testable": "muted" };

function pv(p: number | null) {
  return p == null ? "—" : p < 0.001 ? "< 0.001" : p.toFixed(3);
}

function TestsPanel({ arms }: { arms: any[] }) {
  const tested = arms.filter((a) => a.tests);
  return (
    <Panel title="Significance tests against the baseline" subtitle={`Paired on the tasks both configurations ran. α = ${tested[0].tests.alpha}; fewer than ${tested[0].tests.min_tasks} shared tasks is an insufficient sample and is never called significant.`}>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[860px] text-sm">
          <thead className="text-left text-xs text-muted-foreground">
            <tr><th className="pb-2 font-normal">Configuration</th><th className="pb-2 font-normal">Metric</th><th className="pb-2 font-normal">Shared tasks</th><th className="pb-2 font-normal">Difference vs baseline</th><th className="pb-2 font-normal">Detail</th><th className="pb-2 font-normal">p-value</th><th className="pb-2 font-normal">Result</th><th className="pb-2 font-normal">Method</th></tr>
          </thead>
          <tbody className="divide-y align-top">
            {tested.flatMap((a) => {
              const q = a.tests.quality, s = a.tests.success;
              const name = <><div className="font-medium">{ARCH_NAMES[a.architecture] ?? a.architecture}</div><div className="text-xs text-muted-foreground">{a.model}</div></>;
              return [
                <tr key={`${a.arm_id}q`}>
                  <td className="py-2 pr-3" rowSpan={2}>{name}</td>
                  <td className="py-2">Quality</td>
                  <td className="tabular py-2">{q.tasks}</td>
                  <td className="tabular py-2">{q.mean_diff == null ? "—" : `${q.mean_diff > 0 ? "+" : ""}${(q.mean_diff * 100).toFixed(1)} pts`}</td>
                  <td className="tabular py-2 text-xs text-muted-foreground">{q.diff_ci ? `95% CI ${(q.diff_ci[0] * 100).toFixed(1)} to ${(q.diff_ci[1] * 100).toFixed(1)} pts` : "—"}</td>
                  <td className="tabular py-2">{pv(q.p_value)}</td>
                  <td className="py-2"><Pill tone={VERDICT_TONE[q.verdict]}>{q.verdict}</Pill></td>
                  <td className="py-2 text-xs text-muted-foreground">{q.method}</td>
                </tr>,
                <tr key={`${a.arm_id}s`}>
                  <td className="py-2">Success</td>
                  <td className="tabular py-2">{s.tasks}</td>
                  <td className="tabular py-2">{s.diff == null ? "—" : `${s.diff > 0 ? "+" : ""}${(s.diff * 100).toFixed(1)} pts`}</td>
                  <td className="tabular py-2 text-xs text-muted-foreground">{s.pairs} paired attempts: {s.candidate_only} only this passed, {s.baseline_only} only baseline passed</td>
                  <td className="tabular py-2">{pv(s.p_value)}</td>
                  <td className="py-2"><Pill tone={VERDICT_TONE[s.verdict]}>{s.verdict}</Pill></td>
                  <td className="py-2 text-xs text-muted-foreground">{s.method}</td>
                </tr>,
              ];
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-xs text-muted-foreground">p-values are not adjusted for multiple comparisons. With several configurations, about one comparison in twenty can look significant by chance.</p>
    </Panel>
  );
}

function Bottlenecks({ e }: { e: Experiment }) {
  const [arm, setArm] = useState<string>("");
  const { data } = useApi<any>(`/api/experiments/${e.id}/bottlenecks${arm ? `?arm_id=${arm}` : ""}`);
  const t = useChartTheme();
  if (!data) return <Loading />;
  if (!data.runs) return <Empty title="No graded runs yet">Bottlenecks appear once runs finish.</Empty>;
  const b = t ? base(t) : null;
  const agents = [...data.agents].reverse();
  const opt = t && b && agents.length ? {
    ...b, legend: { ...b.legendStyle, top: 0 }, grid: { ...b.grid, top: 30 },
    tooltip: { ...b.tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: number) => `${Math.round(v * 100)}%` },
    xAxis: { ...b.xAxis, type: "value", max: 1, axisLabel: { ...b.xAxis.axisLabel, formatter: (v: number) => `${Math.round(v * 100)}%` } },
    yAxis: { ...b.yAxis, type: "category", data: agents.map((a: any) => label(a.agent)) },
    series: [
      { name: "Share of cost", type: "bar", barMaxWidth: 12, data: agents.map((a: any) => a.cost_share) },
      { name: "Share of time", type: "bar", barMaxWidth: 12, data: agents.map((a: any) => a.latency_share) },
      { name: "Failure rate", type: "bar", barMaxWidth: 12, data: agents.map((a: any) => a.failure_rate), itemStyle: { color: t.danger } },
    ],
  } : null;
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <NativeSelect aria-label="Configuration" className="w-80" value={arm} onChange={(ev) => setArm(ev.target.value)}>
          <option value="">All configurations</option>
          {e.arms.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
        </NativeSelect>
        <span className="text-xs text-muted-foreground">{data.runs} graded runs</span>
      </div>
      <Panel title="Findings" subtitle="Where cost, time and failures concentrate, measured from each agent's steps.">
        <ul className="list-disc space-y-1 pl-5 text-sm">{data.findings.map((f: string) => <li key={f}>{f}</li>)}</ul>
        <p className="mt-3 text-xs text-muted-foreground">To act on these, run the <Link href="/optimization" className="text-primary hover:underline">optimization engine</Link> or an <Link href="/autonomous" className="text-primary hover:underline">autonomous run</Link>.</p>
      </Panel>
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="By agent">{opt ? <Chart ariaLabel="Share of cost, time and failures by agent" option={opt} height={Math.max(180, agents.length * 44 + 40)} /> : <p className="text-sm text-muted-foreground">One agent only.</p>}</Panel>
        <Panel title="By stage" subtitle="Total step time per stage across runs.">
          <ul className="space-y-1.5 text-sm">
            {data.stages.map((s: any) => {
              const total = data.stages.reduce((x: number, y: any) => x + y.latency_ms, 0) || 1;
              return (
                <li key={s.stage} className="grid grid-cols-[70px_minmax(0,1fr)_70px] items-center gap-2">
                  <span className="text-xs text-muted-foreground">Stage {s.stage}</span>
                  <span className="h-3 rounded bg-secondary/50"><span className="block h-3 rounded bg-primary/60" style={{ width: `${(s.latency_ms / total) * 100}%` }} /></span>
                  <span className="tabular text-right text-xs">{secs(s.latency_ms)}</span>
                </li>
              );
            })}
          </ul>
        </Panel>
      </div>
    </div>
  );
}

function Delta({ v, unit, invert = false }: { v: number; unit: string; invert?: boolean }) {
  const good = invert ? v < 0 : v > 0;
  return <div className={cn("text-xs", Math.abs(v) < 0.05 ? "text-muted-foreground" : good ? "text-success" : "text-destructive")}>{v > 0 ? "+" : ""}{v.toFixed(1)}{unit} vs baseline</div>;
}

/* ---------------- runs ---------------- */

function RunsTable({ runs, onInspect }: { runs: any[]; onInspect: (id: number) => void }) {
  if (!runs.length) return <Empty title="No runs yet">Runs are created when the experiment starts.</Empty>;
  return (
    <Panel>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[820px] text-sm">
          <thead className="text-left text-xs text-muted-foreground">
            <tr><th className="pb-2 font-normal">#</th><th className="pb-2 font-normal">Task</th><th className="pb-2 font-normal">Configuration</th><th className="pb-2 font-normal">Rep</th><th className="pb-2 font-normal">Status</th><th className="pb-2 font-normal">Quality</th><th className="pb-2 font-normal">Latency</th><th className="pb-2 font-normal">Tokens</th><th className="pb-2 font-normal">Cost</th><th /></tr>
          </thead>
          <tbody className="divide-y">
            {runs.map((r) => (
              <tr key={r.id} className="hover:bg-secondary/40">
                <td className="tabular py-2 text-muted-foreground">{r.order_index + 1}</td>
                <td className="py-2"><span className="font-mono text-xs text-muted-foreground">{r.task_key}</span> {r.task_name}</td>
                <td className="py-2 text-xs">{r.arm}</td>
                <td className="tabular py-2">{r.repetition}</td>
                <td className="py-2"><StatusPill status={r.status} />{r.failure_type && <div className="text-xs text-muted-foreground">{label(r.failure_type)}</div>}{r.grading_confidence === "judge_low_confidence" && <div className="text-xs text-warning">local judge</div>}{r.grading_confidence === "grading_failed" && <div className="text-xs text-warning">grading failed</div>}</td>
                <td className="tabular py-2">{r.quality_score == null ? "—" : (r.quality_score * 100).toFixed(0)}</td>
                <td className="tabular py-2">{secs(r.latency_ms)}</td>
                <td className="tabular py-2">{num(r.input_tokens + r.output_tokens)}</td>
                <td className="tabular py-2">{r.cost_usd == null ? (r.status === "pending" ? "—" : costLabel(null, r.cost_basis)) : usd(r.cost_usd)}</td>
                <td className="py-2 text-right">{!["pending"].includes(r.status) && <Button size="xs" variant="ghost" onClick={() => onInspect(r.id)}>Inspect</Button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function RunInspector({ runId, onClose }: { runId: number; onClose: () => void }) {
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40" onClick={onClose}>
      <div className="h-full w-full max-w-3xl overflow-y-auto border-l bg-background p-5 shadow-2xl" onClick={(ev) => ev.stopPropagation()} role="dialog" aria-label="Run inspector">
        <div className="mb-4 flex items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-medium">Run {runId}</h2>
            <Link href={`/traces/${runId}`} className="text-xs text-primary hover:underline">Open the full trace page</Link>
          </div>
          <button onClick={onClose} aria-label="Close" className="rounded p-1 hover:bg-secondary"><X className="size-4" /></button>
        </div>
        <RunView id={runId} compact />
      </div>
    </div>
  );
}
