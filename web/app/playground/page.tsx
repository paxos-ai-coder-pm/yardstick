"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Copy, Download, Loader2, Play, Plus, Save, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Empty, Field, NativeSelect, PageHeader, Panel, Pill, inputCls } from "@/components/ui-bits";
import { API_URL, ApiError, post } from "@/lib/api";
import { date, num, secs, usd } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Target = { provider_key: string; model_id: string };
const DEFAULTS = {
  system_prompt: "You are a concise assistant.",
  user_prompt: "A product has fixed costs of $48,000 a month, sells for $120 a unit and costs $72 a unit to make. How many units a month must it sell to break even?",
  temperature: 0.2, max_tokens: 400, top_p: "", context_window: "", timeout_s: 180, max_retries: 1, reasoning_effort: "",
  tool_permissions: [] as string[], execution_budget_usd: 0.1,
};

export default function PlaygroundPage() {
  const models = useApi<any[]>("/api/models").data;
  const mode = useApi<any>("/api/mode").data;
  const configs = useApi<any[]>("/api/playground/configs");
  const history = useApi<any[]>("/api/playground/runs?limit=20");
  const [targets, setTargets] = useState<Target[]>([]);
  const [cfg, setCfg] = useState(DEFAULTS);
  const [results, setResults] = useState<any[] | null>(null);
  const [running, setRunning] = useState(false);
  const [saveName, setSaveName] = useState("");

  const llms = (models ?? []).filter((m) => m.kind === "llm");
  useEffect(() => {
    if (!targets.length && mode) setTargets([{ provider_key: mode.default_provider, model_id: mode.default_provider === "lmstudio" ? mode.default_local_model : llms.find((m) => m.provider_key === mode.default_provider)?.model_id ?? "" }]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode]);

  async function run(confirm = false) {
    setRunning(true);
    setResults(null);
    try {
      const body = {
        ...cfg, targets, confirm,
        top_p: cfg.top_p === "" ? null : +cfg.top_p,
        context_window: cfg.context_window === "" ? null : +cfg.context_window,
        reasoning_effort: cfg.reasoning_effort || null,
      };
      const r = await post<any>("/api/playground/run", body);
      setResults(r.results);
      history.refresh();
    } catch (e) {
      const err = e as ApiError;
      if (err.status === 409 && (err.detail as any)?.needs_confirmation) {
        if (window.confirm(`${err.message} Run it?`)) return run(true);
      } else toast.error(err.message);
    } finally {
      setRunning(false);
    }
  }

  async function save() {
    try {
      const r = await post<any>("/api/playground/configs", { name: saveName, config: { ...cfg, targets } });
      toast.success(`Saved ${r.name} v${r.version}`);
      configs.refresh();
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  async function duplicate(id: number) {
    try {
      await post(`/api/playground/configs/${id}/duplicate`);
      configs.refresh();
      toast.success("Duplicated");
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  function load(c: any) {
    const { targets: t, ...rest } = c.config;
    setCfg({ ...DEFAULTS, ...rest });
    if (t?.length) setTargets(t);
    setSaveName(c.name);
    toast.success(`Loaded ${c.name} v${c.version}`);
  }

  const set = (k: keyof typeof DEFAULTS) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setCfg({ ...cfg, [k]: e.target.type === "number" ? (e.target.value === "" ? "" : +e.target.value) : e.target.value });

  return (
    <div>
      <PageHeader title="Model playground" description="Run one prompt against up to four models side by side and see latency, tokens and cost for each." />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_300px]">
        <div className="space-y-4">
          <Panel title="Models" actions={<Button size="sm" variant="outline" onClick={() => setTargets([...targets, targets[0] ?? { provider_key: "lmstudio", model_id: "" }])} disabled={targets.length >= 4}><Plus /> Compare another</Button>}>
            <div className="grid gap-2 md:grid-cols-2">
              {targets.map((t, i) => (
                <div key={i} className="flex items-end gap-2">
                  <Field label="Provider">
                    <NativeSelect value={t.provider_key} onChange={(e) => setTargets(targets.map((x, j) => j === i ? { provider_key: e.target.value, model_id: llms.find((m) => m.provider_key === e.target.value)?.model_id ?? "" } : x))} className="w-32">
                      {[...new Set(["lmstudio", ...llms.map((m) => m.provider_key)])].map((p) => <option key={p}>{p}</option>)}
                    </NativeSelect>
                  </Field>
                  <div className="flex-1">
                    <Field label="Model">
                      <NativeSelect value={t.model_id} onChange={(e) => setTargets(targets.map((x, j) => j === i ? { ...x, model_id: e.target.value } : x))}>
                        {!llms.some((m) => m.model_id === t.model_id) && <option>{t.model_id}</option>}
                        {llms.filter((m) => m.provider_key === t.provider_key).map((m) => <option key={m.model_id}>{m.model_id}</option>)}
                      </NativeSelect>
                    </Field>
                  </div>
                  <Button size="icon" variant="ghost" onClick={() => setTargets(targets.filter((_, j) => j !== i))} disabled={targets.length <= 1} aria-label="Remove model"><Trash2 /></Button>
                </div>
              ))}
            </div>
          </Panel>
          <Panel title="Prompt">
            <div className="space-y-3">
              <Field label="System prompt" htmlFor="sys"><textarea id="sys" rows={2} className={cn(inputCls, "h-auto py-1.5")} value={cfg.system_prompt} onChange={set("system_prompt")} /></Field>
              <Field label="User prompt" htmlFor="usr"><textarea id="usr" rows={5} className={cn(inputCls, "h-auto py-1.5")} value={cfg.user_prompt} onChange={set("user_prompt")} /></Field>
              <div className="grid gap-3 sm:grid-cols-4">
                <Field label="Temperature"><input type="number" step="0.1" min={0} max={2} className={inputCls} value={cfg.temperature} onChange={set("temperature")} /></Field>
                <Field label="Max tokens"><input type="number" min={1} className={inputCls} value={cfg.max_tokens} onChange={set("max_tokens")} /></Field>
                <Field label="Top P"><input type="number" step="0.05" min={0} max={1} className={inputCls} value={cfg.top_p} onChange={set("top_p")} placeholder="Default" /></Field>
                <Field label="Context window" hint="Recorded with the run. Local models set it when they load."><input type="number" className={inputCls} value={cfg.context_window} onChange={set("context_window")} placeholder="Model default" /></Field>
                <Field label="Timeout (s)"><input type="number" min={5} className={inputCls} value={cfg.timeout_s} onChange={set("timeout_s")} /></Field>
                <Field label="Retries"><input type="number" min={0} max={5} className={inputCls} value={cfg.max_retries} onChange={set("max_retries")} /></Field>
                <Field label="Budget for this run ($)"><input type="number" step="0.01" min={0} className={inputCls} value={cfg.execution_budget_usd} onChange={set("execution_budget_usd")} /></Field>
                <Field label="Reasoning effort" hint="Only some models use it.">
                  <NativeSelect value={cfg.reasoning_effort} onChange={set("reasoning_effort")}>
                    <option value="">Default</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option>
                  </NativeSelect>
                </Field>
              </div>
              <p className="text-[11px] text-muted-foreground">Tool permissions: none. Playground prompts run without tools; agent tool use is configured per architecture.</p>
              <div className="flex flex-wrap gap-2">
                <Button onClick={() => run()} disabled={running || !targets.length || !cfg.user_prompt.trim()}>{running ? <Loader2 className="animate-spin" /> : <Play />} Run</Button>
                <input className={cn(inputCls, "w-48")} placeholder="Name to save as" value={saveName} onChange={(e) => setSaveName(e.target.value)} />
                <Button variant="outline" onClick={save} disabled={!saveName.trim()}><Save /> Save version</Button>
              </div>
            </div>
          </Panel>
          {running && <Panel><div className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="size-4 animate-spin" /> Waiting for {targets.length} model{targets.length > 1 ? "s" : ""}. Local models on a CPU can take a minute.</div></Panel>}
          {results && (
            <div className={cn("grid gap-4", results.length > 1 && "md:grid-cols-2")}>
              {results.map((r) => (
                <Panel key={r.id} title={r.model_id} subtitle={r.provider_key}>
                  <div className="tabular mb-2 flex flex-wrap gap-1.5">
                    <Pill>{secs(r.latency_ms)}</Pill><Pill>{num(r.input_tokens)} in · {num(r.output_tokens)} out</Pill>
                    <Pill tone={r.cost_usd ? "primary" : "muted"}>{usd(r.cost_usd)}</Pill>
                    {r.price_verified === false && <Pill tone="warning">unverified price</Pill>}
                  </div>
                  {r.ok ? <pre className="max-h-96 overflow-auto whitespace-pre-wrap text-sm">{r.text}</pre> : <p className="text-sm text-destructive">{r.error}</p>}
                </Panel>
              ))}
            </div>
          )}
        </div>
        <aside className="space-y-4">
          <Panel title="Saved configurations">
            {configs.data?.length ? (
              <ul className="space-y-1.5 text-sm">
                {configs.data.map((c) => (
                  <li key={c.id} className="flex items-center justify-between gap-2 rounded-md px-2 py-1 hover:bg-secondary/50">
                    <button className="min-w-0 truncate text-left" onClick={() => load(c)}>{c.name} <span className="text-xs text-muted-foreground">v{c.version}</span></button>
                    <Button size="icon-xs" variant="ghost" onClick={() => duplicate(c.id)} aria-label="Duplicate"><Copy /></Button>
                  </li>
                ))}
              </ul>
            ) : <p className="text-xs text-muted-foreground">Save a prompt to reuse it. Saving under the same name creates a new version.</p>}
          </Panel>
          <Panel title="Recent runs" actions={<div className="flex gap-2 text-xs"><a href={`${API_URL}/api/playground/runs/export?format=csv`} className="inline-flex items-center gap-1 text-primary hover:underline"><Download className="size-3" />CSV</a><a href={`${API_URL}/api/playground/runs/export?format=json`} className="inline-flex items-center gap-1 text-primary hover:underline"><Download className="size-3" />JSON</a></div>}>
            {history.data?.length ? (
              <ul className="space-y-1.5 text-xs">
                {history.data.map((r) => (
                  <li key={r.id} className="flex justify-between gap-2"><span className="truncate">{r.model_id}</span><span className="tabular shrink-0 text-muted-foreground">{secs(r.latency_ms)} · {date(r.created_at)}</span></li>
                ))}
              </ul>
            ) : <Empty title="No runs yet" />}
          </Panel>
        </aside>
      </div>
    </div>
  );
}
