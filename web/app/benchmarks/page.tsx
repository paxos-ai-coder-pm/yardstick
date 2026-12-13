"use client";

import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Loader2, Upload, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ErrorNote, Field, Loading, NativeSelect, PageHeader, Panel, Pill, inputCls } from "@/components/ui-bits";
import { API_URL } from "@/lib/api";
import { label } from "@/lib/format";
import { useApi } from "@/lib/use-api";

export default function BenchmarksPage() {
  const datasets = useApi<any[]>("/api/datasets");
  const [ds, setDs] = useState<number | null>(null);
  const [cat, setCat] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  useEffect(() => {
    if (datasets.data?.length && ds === null) setDs(datasets.data[0].id);
  }, [datasets.data, ds]);
  const tasks = useApi<any[]>(ds ? `/api/datasets/${ds}/tasks` : null);
  const current = datasets.data?.find((d) => d.id === ds);
  const cats = [...new Set((tasks.data ?? []).map((t) => t.category))].sort();
  const shown = (tasks.data ?? []).filter((t) => !cat || t.category === cat);

  return (
    <div>
      <PageHeader title="Benchmarks" description="Versioned task sets. Every configuration in an experiment runs the same tasks." />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <Panel>
          <div className="mb-3 flex flex-wrap items-end gap-2">
            <Field label="Dataset">
              <NativeSelect value={ds ?? ""} onChange={(e) => setDs(+e.target.value)} className="w-72">
                {datasets.data?.map((d) => <option key={d.id} value={d.id}>{d.name} v{d.version}</option>)}
              </NativeSelect>
            </Field>
            <Field label="Category">
              <NativeSelect value={cat} onChange={(e) => setCat(e.target.value)} className="w-52">
                <option value="">All categories</option>
                {cats.map((c) => <option key={c} value={c}>{label(c)}</option>)}
              </NativeSelect>
            </Field>
            {current && <p className="ml-auto text-xs text-muted-foreground">{current.tasks} tasks · {current.deterministic} graded deterministically · {current.holdout} holdout</p>}
          </div>
          {tasks.loading && !tasks.data ? <Loading /> : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[680px] text-sm">
                <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-2 font-normal">Task</th><th className="pb-2 font-normal">Category</th><th className="pb-2 font-normal">Difficulty</th><th className="pb-2 font-normal">Grading</th><th className="pb-2 font-normal">Split</th></tr></thead>
                <tbody className="divide-y">
                  {shown.map((t) => (
                    <tr key={t.id} className="cursor-pointer hover:bg-secondary/40" onClick={() => setOpen(t.id)}>
                      <td className="py-2"><span className="font-mono text-xs text-muted-foreground">{t.task_key}</span> {t.name}</td>
                      <td className="py-2 text-xs">{label(t.category)}</td>
                      <td className="py-2 text-xs">{label(t.difficulty)}</td>
                      <td className="py-2">{t.deterministic ? <Pill tone="success">{label(t.eval_method)}</Pill> : <Pill tone="warning">LLM judge</Pill>}</td>
                      <td className="py-2">{t.split === "holdout" ? <Pill tone="info">holdout</Pill> : <Pill>dev</Pill>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
        <UploadPanel onDone={() => datasets.refresh()} />
      </div>
      {open !== null && <TaskDrawer id={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

function UploadPanel({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);
  const ref = useRef<HTMLInputElement>(null);
  async function upload() {
    if (!file) return;
    setBusy(true);
    setErrors([]);
    const fd = new FormData();
    fd.append("name", name);
    fd.append("file", file);
    try {
      const res = await fetch(`${API_URL}/api/datasets/upload`, { method: "POST", body: fd });
      const body = await res.json();
      if (!res.ok) {
        setErrors(body.detail?.errors ?? [body.detail?.message ?? body.detail ?? "Upload failed"]);
        return;
      }
      toast.success(`Uploaded ${body.tasks} tasks as version ${body.version}`);
      setFile(null);
      if (ref.current) ref.current.value = "";
      onDone();
    } catch {
      setErrors(["Can't reach the API."]);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Panel title="Upload a dataset" subtitle="CSV or JSON, up to 2 MB. Uploading under an existing name creates a new version.">
      <div className="space-y-3">
        <Field label="Dataset name"><input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="Support ticket triage" /></Field>
        <input ref={ref} type="file" accept=".csv,.json" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="block w-full text-xs file:mr-3 file:rounded-md file:border-0 file:bg-secondary file:px-3 file:py-1.5 file:text-foreground" />
        <Button size="sm" onClick={upload} disabled={!file || !name.trim() || busy}>{busy ? <Loader2 className="animate-spin" /> : <Upload />} Upload</Button>
        {errors.length > 0 && <ErrorNote error={{ message: errors.join(" · ") }} />}
        <details className="text-xs text-muted-foreground">
          <summary className="cursor-pointer">Required columns</summary>
          <p className="mt-2">task_key, name, description, category, difficulty (beginner, intermediate, advanced, expert), eval_method (exact_match, numeric, json_schema, contains_all, sql_result, unit_tests, judge), eval_config (JSON). Optional: split, input_data, reference_answer, acceptance_criteria, max_time_s, max_cost_usd.</p>
          <p className="mt-1">Example eval_config for numeric: {`{"value": 42, "tolerance": 0.5}`}</p>
        </details>
      </div>
    </Panel>
  );
}

function TaskDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const { data } = useApi<any>(`/api/tasks/${id}`);
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40" onClick={onClose}>
      <div className="h-full w-full max-w-xl overflow-y-auto border-l bg-background p-5" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Task detail">
        <div className="mb-3 flex items-start justify-between">
          <h2 className="font-heading text-lg font-semibold">{data ? `${data.task_key} ${data.name}` : "Task"}</h2>
          <button onClick={onClose} aria-label="Close" className="rounded p-1 hover:bg-secondary"><X className="size-4" /></button>
        </div>
        {!data ? <Loading /> : (
          <div className="space-y-4 text-sm">
            <div className="flex flex-wrap gap-1.5"><Pill>{label(data.category)}</Pill><Pill>{label(data.difficulty)}</Pill><Pill tone={data.deterministic ? "success" : "warning"}>{label(data.eval_method)}</Pill><Pill tone={data.split === "holdout" ? "info" : "muted"}>{data.split}</Pill></div>
            {[["Description", data.description], ["Acceptance criteria", data.acceptance_criteria], ["Reference answer", data.reference_answer]].map(([t, v]) => (
              <section key={t}><h3 className="mb-1 text-xs font-medium text-muted-foreground">{t}</h3><pre className="whitespace-pre-wrap rounded-md bg-card p-2 font-mono text-[12px]">{v}</pre></section>
            ))}
            <section><h3 className="mb-1 text-xs font-medium text-muted-foreground">Grader configuration</h3><pre className="max-h-60 overflow-auto whitespace-pre-wrap rounded-md bg-card p-2 font-mono text-[11px]">{JSON.stringify(data.eval_config, null, 2)}</pre></section>
            <p className="text-xs text-muted-foreground">Agents only ever see the description. The reference answer and grader settings stay with the evaluation engine.</p>
          </div>
        )}
      </div>
    </div>
  );
}
