"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Plus, Repeat } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Empty, Field, inputCls, Loading, NativeSelect, PageHeader, Panel, StatusPill } from "@/components/ui-bits";
import { ApiError, post } from "@/lib/api";
import { date, usd } from "@/lib/format";
import { useApi } from "@/lib/use-api";

const METRICS: [string, string][] = [["cost_per_success", "Reduce cost per successful task"], ["success_rate", "Raise success rate"], ["quality", "Raise quality"], ["latency_p95", "Reduce P95 latency"]];

export default function AutonomousPage() {
  const list = useApi<any[]>("/api/autonomous", 5000);
  const [creating, setCreating] = useState(false);
  return (
    <div>
      <PageHeader
        title="Autonomous experiments"
        description="Give it a goal and constraints. It measures a baseline, then changes one thing at a time, runs a controlled experiment, and keeps a change only when the 95% confidence interval clears your target. The winner is checked on holdout tasks and rolled back if it fails there."
        actions={!creating && <Button size="sm" onClick={() => setCreating(true)}><Plus /> New autonomous run</Button>}
      />
      {creating && <CreateForm onCancel={() => setCreating(false)} />}
      {!list.data ? <Loading /> : list.data.length === 0 ? (
        !creating && <Empty title="No autonomous runs yet" action={<Button size="sm" onClick={() => setCreating(true)}><Repeat /> Start one</Button>}>A run needs a baseline configuration, a goal and at least one thing to try.</Empty>
      ) : (
        <Panel title="Runs">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-2 font-normal">Run</th><th className="pb-2 font-normal">Goal</th><th className="pb-2 font-normal">Status</th><th className="pb-2 font-normal">Iterations</th><th className="pb-2 font-normal">Accepted</th><th className="pb-2 font-normal">Holdout</th><th className="pb-2 font-normal">Spent</th><th className="pb-2 font-normal">Created</th></tr></thead>
            <tbody className="divide-y">
              {list.data.map((r) => (
                <tr key={r.id} className="hover:bg-secondary/40">
                  <td className="py-2"><Link href={`/autonomous/${r.id}`} className="font-medium hover:text-primary">{r.name}</Link></td>
                  <td className="py-2 text-xs">{METRICS.find(([k]) => k === r.goal.metric)?.[1]} by {r.goal.target_pct}%</td>
                  <td className="py-2"><StatusPill status={r.status} /></td>
                  <td className="tabular py-2">{r.iterations_done} / {r.settings.max_iterations}</td>
                  <td className="tabular py-2">{r.accepted}</td>
                  <td className="py-2 text-xs">{r.holdout_status ?? "—"}</td>
                  <td className="tabular py-2">{usd(r.spent_usd, 4)} <span className="text-xs text-muted-foreground">of {usd(r.settings.max_spend_usd)}</span></td>
                  <td className="py-2 text-xs text-muted-foreground">{date(r.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      )}
    </div>
  );
}

function CreateForm({ onCancel }: { onCancel: () => void }) {
  const router = useRouter();
  const configs = useApi<any[]>("/api/agent-configs").data;
  const models = useApi<any[]>("/api/models").data;
  const mode = useApi<any>("/api/mode").data;
  const llms = (models ?? []).filter((m) => m.kind === "llm" && m.provider_key !== "demo-hosted");
  const [name, setName] = useState("Cut cost per success");
  const [metric, setMetric] = useState("cost_per_success");
  const [target, setTarget] = useState("30");
  const [step, setStep] = useState("");
  const [minSuccess, setMinSuccess] = useState("0.9");
  const [maxP95, setMaxP95] = useState("60");
  const [baseCfg, setBaseCfg] = useState<number | null>(null);
  const [baseModel, setBaseModel] = useState("");
  const [tryCfgs, setTryCfgs] = useState<number[]>([]);
  const [tryModels, setTryModels] = useState<string[]>([]);
  const [tokens, setTokens] = useState("");
  const [retries, setRetries] = useState("");
  const [maxTokens, setMaxTokens] = useState("2000");
  const [spend, setSpend] = useState("0.45");
  const [iters, setIters] = useState("3");
  const [minutes, setMinutes] = useState("60");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (configs && baseCfg === null) setBaseCfg(configs.find((c) => c.architecture === "eight")?.id ?? configs[0]?.id ?? null);
  }, [configs, baseCfg]);
  // The baseline model must be one the dropdown actually lists, or the form would submit a model it
  // doesn't show. Prefer the mode's default when it is listed, otherwise the first listed model.
  const modelOptions = llms.map((m) => `${m.provider_key}::${m.model_id}`);
  const optionsKey = modelOptions.join("|");
  const baseModelValid = modelOptions.includes(baseModel);
  useEffect(() => {
    if (!models || !mode || baseModelValid) return;
    const def = `${mode.default_provider}::${mode.default_model}`;
    setBaseModel(modelOptions.includes(def) ? def : modelOptions[0] ?? "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [models, mode, baseModelValid, optionsKey]);

  async function submit(start: boolean) {
    if (!baseCfg || !baseModelValid) return;
    setBusy(true);
    const [provider_key, model_id] = baseModel.split("::");
    const list = (v: string) => v.split(",").map((x) => parseInt(x.trim(), 10)).filter((x) => !Number.isNaN(x));
    try {
      const r = await post<any>("/api/autonomous", {
        name, goal: { metric, target_pct: Number(target), step_target_pct: step ? Number(step) : null },
        constraints: { min_success_rate: minSuccess ? Number(minSuccess) : null, max_p95_latency_s: maxP95 ? Number(maxP95) : null },
        baseline: { agent_configuration_id: baseCfg, provider_key, model_id },
        agent_configuration_ids: tryCfgs,
        models: tryModels.map((m) => { const [p, id] = m.split("::"); return { agent_configuration_id: baseCfg, provider_key: p, model_id: id }; }),
        max_tokens_options: list(tokens), max_retries_options: list(retries),
        params: { max_tokens: Number(maxTokens) || 2000, temperature: 0.2, max_retries: 2, timeout_s: 300 },
        max_spend_usd: Number(spend), max_iterations: Number(iters), max_minutes: Number(minutes),
      });
      if (start) {
        try {
          await post(`/api/autonomous/${r.id}/start`, {});
        } catch (e) {
          const d = (e as ApiError).detail as any;
          if (d?.needs_confirmation && window.confirm(`${d.message} Start anyway?`)) await post(`/api/autonomous/${r.id}/start`, { confirm: true });
          else if (!d?.needs_confirmation) throw e;
        }
      }
      router.push(`/autonomous/${r.id}`);
    } catch (e) {
      toast.error((e as ApiError).message);
      setBusy(false);
    }
  }

  const toggle = <T,>(arr: T[], v: T) => (arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);
  return (
    <Panel title="New autonomous run" className="mb-4">
      {!configs || !models ? <Loading /> : (
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="space-y-3">
            <h3 className="text-sm font-medium">Goal and constraints</h3>
            <Field label="Name"><input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
            <Field label="Target metric"><NativeSelect value={metric} onChange={(e) => setMetric(e.target.value)}>{METRICS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</NativeSelect></Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Goal: improve by (%)" hint="Against the baseline."><input className={inputCls} type="number" min={1} value={target} onChange={(e) => setTarget(e.target.value)} /></Field>
              <Field label="Per-change target (%)" hint="Blank = the goal."><input className={inputCls} type="number" min={1} value={step} onChange={(e) => setStep(e.target.value)} /></Field>
              <Field label="Min success rate"><input className={inputCls} type="number" step="0.05" min={0} max={1} value={minSuccess} onChange={(e) => setMinSuccess(e.target.value)} /></Field>
              <Field label="Max P95 latency (s)"><input className={inputCls} type="number" min={1} value={maxP95} onChange={(e) => setMaxP95(e.target.value)} /></Field>
            </div>
            <p className="text-xs text-muted-foreground">A change is kept only if the 95% CI of its improvement is above the per-change target and every constraint holds.</p>
          </div>
          <div className="space-y-3">
            <h3 className="text-sm font-medium">Baseline and what to try</h3>
            <Field label="Baseline architecture"><NativeSelect value={baseCfg ?? ""} onChange={(e) => setBaseCfg(+e.target.value)}>{configs.map((c) => <option key={c.id} value={c.id}>{c.name}{c.builtin ? "" : ` v${c.version}`} ({c.agents} agents)</option>)}</NativeSelect></Field>
            <Field label="Baseline model"><NativeSelect value={baseModel} onChange={(e) => setBaseModel(e.target.value)}>{llms.map((m) => <option key={`${m.provider_key}::${m.model_id}`} value={`${m.provider_key}::${m.model_id}`}>{m.provider} · {m.model_id}</option>)}</NativeSelect></Field>
            <fieldset><legend className="mb-1 text-xs font-medium text-muted-foreground">Architectures to try</legend>
              <div className="grid grid-cols-2 gap-1 text-sm">{configs.filter((c) => c.id !== baseCfg).map((c) => <label key={c.id} className="flex items-center gap-1.5"><input type="checkbox" checked={tryCfgs.includes(c.id)} onChange={() => setTryCfgs(toggle(tryCfgs, c.id))} /> <span className="truncate">{c.name}</span></label>)}</div>
            </fieldset>
            <fieldset><legend className="mb-1 text-xs font-medium text-muted-foreground">Models to try</legend>
              <div className="grid gap-1 text-sm">{llms.filter((m) => `${m.provider_key}::${m.model_id}` !== baseModel).map((m) => { const k = `${m.provider_key}::${m.model_id}`; return <label key={k} className="flex items-center gap-1.5"><input type="checkbox" checked={tryModels.includes(k)} onChange={() => setTryModels(toggle(tryModels, k))} /> {m.provider} · {m.model_id}{m.price == null && !m.is_local ? " (no price)" : ""}</label>; })}</div>
            </fieldset>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Max tokens to try" hint="Comma-separated, e.g. 1000, 1500"><input className={inputCls} value={tokens} onChange={(e) => setTokens(e.target.value)} /></Field>
              <Field label="Retry limits to try" hint="e.g. 0, 1"><input className={inputCls} value={retries} onChange={(e) => setRetries(e.target.value)} /></Field>
            </div>
          </div>
          <div className="space-y-3">
            <h3 className="text-sm font-medium">Stopping conditions</h3>
            <Field label="Spend limit ($)" hint="Hard limit. Checked before every experiment."><input className={inputCls} type="number" step="0.05" min={0.01} value={spend} onChange={(e) => setSpend(e.target.value)} /></Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Max iterations"><input className={inputCls} type="number" min={1} max={20} value={iters} onChange={(e) => setIters(e.target.value)} /></Field>
              <Field label="Max minutes"><input className={inputCls} type="number" min={1} value={minutes} onChange={(e) => setMinutes(e.target.value)} /></Field>
            </div>
            <Field label="Max tokens per agent call (baseline)"><input className={inputCls} type="number" min={16} max={8192} value={maxTokens} onChange={(e) => setMaxTokens(e.target.value)} /></Field>
            <p className="text-xs text-muted-foreground">Runs on the dev split, then validates on the holdout split. It also stops when the goal is reached, after two changes in a row fail, or when you press Stop.</p>
            <div className="flex gap-2 pt-2">
              <Button variant="outline" onClick={onCancel} disabled={busy}>Cancel</Button>
              <Button variant="outline" onClick={() => submit(false)} disabled={busy || !baseModelValid}>Save draft</Button>
              <Button onClick={() => submit(true)} disabled={busy || !baseModelValid || (!tryCfgs.length && !tryModels.length && !tokens && !retries)}>{busy ? "Starting…" : "Start"}</Button>
            </div>
          </div>
        </div>
      )}
    </Panel>
  );
}
