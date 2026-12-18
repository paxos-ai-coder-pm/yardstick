"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Download, Eye, FileText, Trash2 } from "lucide-react";
import { useAppState } from "@/components/app-state";
import { ReportSections } from "@/components/report-view";
import { Button } from "@/components/ui/button";
import { Empty, ErrorNote, Field, inputCls, Loading, NativeSelect, PageHeader, Panel, SimulatedBadge } from "@/components/ui-bits";
import { api, API_URL, ApiError, post } from "@/lib/api";
import { date } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const FORMATS = [
  { f: "pdf", l: "PDF" },
  { f: "xlsx", l: "Excel" },
  { f: "csv", l: "CSV" },
  { f: "json", l: "JSON" },
];

export default function ReportsPage() {
  const { source } = useAppState();
  const exps = useApi<any[]>(`/api/finance/experiments?source=${source}`).data;
  const scenarios = useApi<any[]>("/api/finance/scenarios").data;
  const reports = useApi<any[]>("/api/reports");
  const [expId, setExpId] = useState<number | null>(null);
  const [title, setTitle] = useState("");
  const [problem, setProblem] = useState("");
  const [cand, setCand] = useState<string>("");
  const [baseline, setBaseline] = useState<"arm" | "manual">("arm");
  const [scenario, setScenario] = useState<string>("");
  const [open, setOpen] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    if (exps?.length && !exps.some((e) => e.id === expId)) setExpId((exps.find((e) => e.arms.length > 1) ?? exps[0]).id);
  }, [exps, expId]);
  const exp = exps?.find((e) => e.id === expId);
  const expScenarios = (scenarios ?? []).filter((s) => s.experiment_id === expId);

  async function generate() {
    if (!expId) return;
    setBusy(true);
    setError(null);
    try {
      const r = await post<any>("/api/reports", {
        experiment_id: expId, title: title || null, business_problem: problem || null,
        candidate_arm_id: cand ? Number(cand) : null, baseline, scenario_id: scenario ? Number(scenario) : null,
      });
      setOpen(r);
      reports.refresh();
      toast.success("Report generated. Download it in any format.");
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  }
  async function view(id: number) {
    setOpen(await api<any>(`/api/reports/${id}`));
  }
  async function remove(id: number) {
    await api(`/api/reports/${id}`, { method: "DELETE" });
    if (open?.id === id) setOpen(null);
    reports.refresh();
  }

  return (
    <div>
      <PageHeader title="Executive reports" description="A report for leadership built from one experiment's stored results: methodology, comparisons with significance tests, financial analysis, failures, recommendations and risks. No figure in it is written by a model." showSource />
      <div className="grid gap-4 xl:grid-cols-[380px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Panel title="New report">
            {!exps ? <Loading /> : exps.length === 0 ? (
              <Empty title="No experiment with graded runs">Run an experiment first{source === "live" ? ", or switch to demo data" : ""}.</Empty>
            ) : (
              <div className="space-y-3">
                <Field label="Experiment">
                  <NativeSelect value={expId ?? ""} onChange={(e) => { setExpId(+e.target.value); setCand(""); setScenario(""); }}>
                    {exps.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
                  </NativeSelect>
                </Field>
                <Field label="Title" hint="Blank uses the experiment's name.">
                  <input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} />
                </Field>
                <Field label="Business problem" hint="Why this experiment matters. Blank uses the experiment's description.">
                  <textarea className={cn(inputCls, "h-24 py-1.5")} value={problem} onChange={(e) => setProblem(e.target.value)} maxLength={4000} />
                </Field>
                <Field label="Configuration to analyze financially" hint={scenario ? "Set by the scenario: the report compares the same two configurations it did." : "Default: the cheapest per success whose success rate isn't significantly worse."}>
                  <NativeSelect value={cand} onChange={(e) => setCand(e.target.value)} disabled={!!scenario}>
                    <option value="">Pick automatically</option>
                    {exp?.arms.map((a: any) => <option key={a.id} value={a.id}>{a.label}</option>)}
                  </NativeSelect>
                </Field>
                <Field label="Financial baseline">
                  <NativeSelect value={baseline} onChange={(e) => setBaseline(e.target.value as "arm" | "manual")} disabled={!!scenario}>
                    <option value="arm">The experiment&apos;s baseline configuration</option>
                    <option value="manual">The manual process (no AI)</option>
                  </NativeSelect>
                </Field>
                <Field label="Financial assumptions" hint="Save a scenario in the ROI calculator to use your own.">
                  <NativeSelect value={scenario} onChange={(e) => setScenario(e.target.value)}>
                    <option value="">Defaults</option>
                    {expScenarios.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                  </NativeSelect>
                </Field>
                <ErrorNote error={error} />
                <Button className="w-full" onClick={generate} disabled={busy || !expId}><FileText /> {busy ? "Generating…" : "Generate report"}</Button>
              </div>
            )}
          </Panel>
          <Panel title="Generated reports">
            {!reports.data ? <Loading /> : reports.data.length === 0 ? <p className="text-sm text-muted-foreground">None yet.</p> : (
              <ul className="divide-y text-sm">
                {reports.data.map((r) => (
                  <li key={r.id} className={cn("flex items-center justify-between gap-2 py-2", open?.id === r.id && "text-primary")}>
                    <button className="min-w-0 text-left" onClick={() => view(r.id)}>
                      <div className="truncate">{r.title}</div>
                      <div className="text-xs text-muted-foreground">{date(r.created_at)}{r.data_source === "demo" && " · simulated"}</div>
                    </button>
                    <div className="flex shrink-0 gap-1">
                      <Button size="icon-xs" variant="ghost" aria-label="View report" onClick={() => view(r.id)}><Eye /></Button>
                      <Button size="icon-xs" variant="ghost" aria-label="Delete report" onClick={() => remove(r.id)}><Trash2 /></Button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
        <div className="min-w-0">
          {!open ? (
            <Empty title="No report open">Generate a report, or open one from the list. The preview is exactly what the exports contain.</Empty>
          ) : (
            <Panel>
              <div className="mb-4 flex flex-wrap items-start justify-between gap-3 border-b pb-4">
                <div>
                  <h2 className="text-xl font-medium">{open.content.title}</h2>
                  <p className="text-xs text-muted-foreground">Generated {new Date(open.content.generated_at).toLocaleString()} · report {open.id}</p>
                  {open.content.simulated && <SimulatedBadge className="mt-1" />}
                </div>
                <div className="flex flex-wrap gap-1.5" role="group" aria-label="Download">
                  {FORMATS.map(({ f, l }) => (
                    <a key={f} href={`${API_URL}/api/reports/${open.id}/export?format=${f}`} className="inline-flex h-7 items-center gap-1 rounded-md border px-2.5 text-[0.8rem] hover:bg-secondary">
                      <Download className="size-3.5" /> {l}
                    </a>
                  ))}
                </div>
              </div>
              <nav className="mb-5 flex flex-wrap gap-x-3 gap-y-1 text-xs" aria-label="Sections">
                {open.content.sections.map((s: any) => <a key={s.key} href={`#sec-${s.key}`} className="text-muted-foreground hover:text-foreground">{s.title}</a>)}
              </nav>
              <ReportSections sections={open.content.sections} />
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
}
