"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { CheckCircle2, CircleAlert, KeyRound, Loader2, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ErrorNote, Field, Loading, NativeSelect, PageHeader, Panel, Pill, inputCls } from "@/components/ui-bits";
import { post, put } from "@/lib/api";
import { date, usd } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { ProductAnalyticsPanel } from "@/components/product-analytics";

export default function SettingsPage() {
  return (
    <div>
      <PageHeader title="Settings" description="Connect providers, set budget caps, enter model prices and see product analytics." />
      <div className="space-y-4">
        <Providers />
        <div className="grid gap-4 lg:grid-cols-2">
          <BudgetPanel />
          <PricingPanel />
        </div>
        <ProductAnalyticsPanel />
      </div>
    </div>
  );
}

function Providers() {
  const { data, error, loading, refresh } = useApi<any[]>("/api/providers");
  const [busy, setBusy] = useState<string | null>(null);
  const [customUrl, setCustomUrl] = useState("");

  async function discover(key: string) {
    setBusy(key);
    try {
      const r = await post<any>(`/api/providers/${key}/discover`);
      toast.success(`Found ${r.discovered.length} models`);
      refresh();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function saveCustom() {
    try {
      await put("/api/providers/custom", { base_url: customUrl });
      toast.success("Custom endpoint saved");
      refresh();
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  return (
    <Panel title="AI providers" subtitle="Live runs use DeepSeek when its key is set, then Anthropic, then LM Studio."
      actions={<Button size="sm" variant="ghost" onClick={refresh}><RefreshCw /> Check again</Button>}>
      <ErrorNote error={error} />
      {loading && !data ? <Loading label="Checking providers" /> : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {data?.map((p) => {
            const llms = p.models.filter((m: any) => m.kind === "llm");
            const ok = p.reachable;
            return (
              <div key={p.key} className="rounded-lg border bg-elevated/30 p-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-sm font-medium">
                    {ok ? <CheckCircle2 className="size-4 text-success" /> : <CircleAlert className="size-4 text-muted-foreground" />}
                    {p.name}
                  </div>
                  {p.is_local ? <Pill tone="info">local</Pill> : p.credentials ? <Pill tone="success">key set</Pill> : <Pill>no key</Pill>}
                </div>
                <p className="mt-1 line-clamp-2 text-xs text-muted-foreground" title={p.status}>{ok ? p.status : p.status || "Not reachable"}</p>
                {llms.length > 0 && <p className="mt-2 text-xs text-muted-foreground">{llms.length} models known: {llms.slice(0, 3).map((m: any) => m.model_id).join(", ")}{llms.length > 3 ? "…" : ""}</p>}
                {!p.is_local && !p.credentials && (
                  <p className="mt-2 text-xs text-muted-foreground">
                    <KeyRound className="mr-1 inline size-3.5 align-[-2px]" />
                    Add <code className="font-mono text-foreground">{p.key.toUpperCase()}_API_KEY</code> to the <code className="font-mono">.env</code> file and restart the API. Keys never reach the browser.
                  </p>
                )}
                {p.key === "custom" && (
                  <div className="mt-2 flex gap-1">
                    <input className={inputCls} placeholder={p.base_url ?? "http://localhost:8080/v1"} value={customUrl} onChange={(e) => setCustomUrl(e.target.value)} aria-label="Custom endpoint URL" />
                    <Button size="sm" variant="outline" onClick={saveCustom} disabled={!/^https?:\/\//.test(customUrl)}>Save</Button>
                  </div>
                )}
                {ok && (
                  <Button size="sm" variant="outline" className="mt-3" onClick={() => discover(p.key)} disabled={busy === p.key}>
                    {busy === p.key ? <Loader2 className="animate-spin" /> : <RefreshCw />} Discover models
                  </Button>
                )}
              </div>
            );
          })}
        </div>
      )}
    </Panel>
  );
}

function BudgetPanel() {
  const { data, refresh } = useApi<any>("/api/settings/budget");
  const [form, setForm] = useState({ experiment_cap_usd: "", monthly_cap_usd: "", confirm_threshold_usd: "" });
  useEffect(() => {
    if (data) setForm({ experiment_cap_usd: String(data.experiment_cap_usd), monthly_cap_usd: String(data.monthly_cap_usd), confirm_threshold_usd: String(data.confirm_threshold_usd) });
  }, [data]);
  async function save() {
    try {
      await put("/api/settings/budget", { experiment_cap_usd: +form.experiment_cap_usd, monthly_cap_usd: +form.monthly_cap_usd, confirm_threshold_usd: +form.confirm_threshold_usd });
      toast.success("Budget saved");
      refresh();
    } catch (e) {
      toast.error((e as Error).message);
    }
  }
  return (
    <Panel title="Budget caps" subtitle="Hard limits. Experiments stop as soon as actual spend reaches a cap.">
      {data && (
        <div className="mb-4">
          <div className="flex justify-between text-xs text-muted-foreground"><span>Spent this month</span><span className="tabular">{usd(data.month_spend_usd, 2)} of {usd(data.monthly_cap_usd, 2)}</span></div>
          <div className="mt-1 h-1.5 overflow-hidden rounded bg-secondary"><div className="h-full bg-primary" style={{ width: `${Math.min(100, (data.month_spend_usd / Math.max(data.monthly_cap_usd, 0.0001)) * 100)}%` }} /></div>
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Per experiment ($)"><input type="number" min={0} step="0.5" className={inputCls} value={form.experiment_cap_usd} onChange={(e) => setForm({ ...form, experiment_cap_usd: e.target.value })} /></Field>
        <Field label="Per month ($)"><input type="number" min={0} step="1" className={inputCls} value={form.monthly_cap_usd} onChange={(e) => setForm({ ...form, monthly_cap_usd: e.target.value })} /></Field>
        <Field label="Ask me above ($)"><input type="number" min={0} step="0.1" className={inputCls} value={form.confirm_threshold_usd} onChange={(e) => setForm({ ...form, confirm_threshold_usd: e.target.value })} /></Field>
      </div>
      <Button size="sm" className="mt-3" onClick={save}>Save caps</Button>
    </Panel>
  );
}

function PricingPanel() {
  const prices = useApi<any[]>("/api/pricing");
  const models = useApi<any[]>("/api/models").data;
  const paid = (models ?? []).filter((m) => !m.is_local && m.kind === "llm");
  const [form, setForm] = useState({ provider_key: "deepseek", model_id: "", input_per_mtok: "", output_per_mtok: "", cached_input_per_mtok: "", verified: false, source_note: "" });
  async function save() {
    try {
      await post("/api/pricing", { ...form, input_per_mtok: +form.input_per_mtok, output_per_mtok: +form.output_per_mtok, cached_input_per_mtok: form.cached_input_per_mtok === "" ? null : +form.cached_input_per_mtok, source_note: form.source_note || "Entered by user" });
      toast.success("Price saved");
      prices.refresh();
    } catch (e) {
      toast.error((e as Error).message);
    }
  }
  return (
    <Panel title="Model pricing" subtitle="USD per million tokens. Paid models without a price can't run. Local models have no API fee.">
      <div className="grid gap-2 sm:grid-cols-2">
        <Field label="Provider">
          <NativeSelect value={form.provider_key} onChange={(e) => setForm({ ...form, provider_key: e.target.value })}>
            {["deepseek", "anthropic", "openai", "gemini"].map((p) => <option key={p}>{p}</option>)}
          </NativeSelect>
        </Field>
        <Field label="Model ID">
          <input list="paid-models" className={inputCls} value={form.model_id} onChange={(e) => setForm({ ...form, model_id: e.target.value })} placeholder="As the provider names it" />
          <datalist id="paid-models">{paid.filter((m) => m.provider_key === form.provider_key).map((m) => <option key={m.model_id} value={m.model_id} />)}</datalist>
        </Field>
        <Field label="Input $ / M tokens"><input type="number" min={0} step="0.01" className={inputCls} value={form.input_per_mtok} onChange={(e) => setForm({ ...form, input_per_mtok: e.target.value })} /></Field>
        <Field label="Output $ / M tokens"><input type="number" min={0} step="0.01" className={inputCls} value={form.output_per_mtok} onChange={(e) => setForm({ ...form, output_per_mtok: e.target.value })} /></Field>
        <Field label="Cached input $ / M tokens" hint="Optional. Leave blank if the provider has no cached-input discount."><input type="number" min={0} step="0.001" className={inputCls} value={form.cached_input_per_mtok} onChange={(e) => setForm({ ...form, cached_input_per_mtok: e.target.value })} /></Field>
        <Field label="Source"><input className={inputCls} value={form.source_note} onChange={(e) => setForm({ ...form, source_note: e.target.value })} placeholder="e.g. provider pricing page, 2026-12-12" /></Field>
        <label className="flex items-center gap-2 self-end pb-1.5 text-sm"><input type="checkbox" className="accent-[var(--primary)]" checked={form.verified} onChange={(e) => setForm({ ...form, verified: e.target.checked })} /> I checked this on the provider&apos;s pricing page</label>
      </div>
      <Button size="sm" className="mt-3" onClick={save} disabled={!form.model_id || form.input_per_mtok === "" || form.output_per_mtok === ""}>Add price</Button>
      <div className="mt-4 overflow-x-auto">
        {prices.data?.length ? (
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-1 font-normal">Model</th><th className="pb-1 font-normal">In / Out</th><th className="pb-1 font-normal">Since</th><th className="pb-1 font-normal" /></tr></thead>
            <tbody className="divide-y">
              {prices.data.map((p) => (
                <tr key={p.id}>
                  <td className="py-1.5">{p.model_id}<div className="text-xs text-muted-foreground">{p.source_note}</div></td>
                  <td className="tabular py-1.5">${p.input_per_mtok} / ${p.output_per_mtok}</td>
                  <td className="py-1.5 text-xs">{date(p.effective_date)}</td>
                  <td className="py-1.5">{p.verified ? <Pill tone="success">verified</Pill> : <Pill tone="warning">unverified</Pill>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p className="text-xs text-muted-foreground">No prices entered. That&apos;s fine while you only run local models.</p>}
      </div>
    </Panel>
  );
}
