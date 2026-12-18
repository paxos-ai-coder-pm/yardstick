"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { useAppState } from "@/components/app-state";
import { EmptyTraces } from "@/components/run-view";
import { Button } from "@/components/ui/button";
import { costLabel, ErrorNote, inputCls, Loading, NativeSelect, PageHeader, Panel, Pill, SimulatedBadge, SourceBadge, StatusPill } from "@/components/ui-bits";
import { ARCH_NAMES, date, num, secs, usd } from "@/lib/format";
import { useApi, useSourceState } from "@/lib/use-api";

const EMPTY = { status: "", failure_type: "", architecture: "", model: "", experiment_id: "" };

export default function TracesPage() {
  const { source } = useAppState();
  const [f, setF] = useSourceState(source, EMPTY);
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useSourceState(source, 1);
  const opts = useApi<any>(`/api/dashboard/filters?source=${source}`).data;
  const tax = useApi<any[]>("/api/failures/taxonomy").data;
  useEffect(() => {
    const t = setTimeout(() => { setQuery(q); setPage(1); }, 300);
    return () => clearTimeout(t);
  }, [q]);
  const params = new URLSearchParams({
    source, page: String(page), page_size: "50",
    ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)),
    ...(query ? { q: query } : {}),
  });
  const { data, error } = useApi<any>(`/api/traces?${params}`);
  const set = (k: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLSelectElement>) => { setF({ ...f, [k]: e.target.value }); setPage(1); };
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <div>
      <PageHeader
        title="Execution traces"
        description="Every finished run across experiments. Open one to see each agent's inputs, outputs, timing, retries, evaluation and why it failed, then replay it with changes."
        showSource
      />
      <Panel>
        <div className="mb-3 grid gap-2 sm:grid-cols-3 lg:grid-cols-6">
          <label className="relative sm:col-span-3 lg:col-span-1">
            <span className="sr-only">Search runs</span>
            <Search className="pointer-events-none absolute top-2 left-2 size-4 text-muted-foreground" aria-hidden />
            <input className={inputCls + " pl-8"} placeholder="Task, error or output" value={q} onChange={(e) => setQ(e.target.value)} />
          </label>
          <NativeSelect aria-label="Status" value={f.status} onChange={set("status")}>
            <option value="">Any status</option>
            {["succeeded", "failed", "budget_exhausted", "cancelled"].map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
          </NativeSelect>
          <NativeSelect aria-label="Failure type" value={f.failure_type} onChange={set("failure_type")}>
            <option value="">Any failure type</option>
            {tax?.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
          </NativeSelect>
          <NativeSelect aria-label="Architecture" value={f.architecture} onChange={set("architecture")}>
            <option value="">Any architecture</option>
            {opts?.architectures.map((a: string) => <option key={a} value={a}>{ARCH_NAMES[a] ?? a}</option>)}
          </NativeSelect>
          <NativeSelect aria-label="Model" value={f.model} onChange={set("model")}>
            <option value="">Any model</option>
            {opts?.models.map((m: string) => <option key={m} value={m}>{m}</option>)}
          </NativeSelect>
          <NativeSelect aria-label="Experiment" value={f.experiment_id} onChange={set("experiment_id")}>
            <option value="">Any experiment</option>
            {opts?.experiments.map((e: any) => <option key={e.id} value={e.id}>{e.name}</option>)}
          </NativeSelect>
        </div>
        {error && !data ? <ErrorNote error={error} /> : !data ? <Loading /> : data.items.length === 0 ? <EmptyTraces /> : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[900px] text-sm">
                <thead className="text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="pb-2 font-normal">Run</th><th className="pb-2 font-normal">Task</th><th className="pb-2 font-normal">Configuration</th>
                    <th className="pb-2 font-normal">Result</th><th className="pb-2 font-normal">Agents</th><th className="pb-2 font-normal">Latency</th>
                    <th className="pb-2 font-normal">Tokens</th><th className="pb-2 font-normal">Cost</th><th className="pb-2 font-normal">Finished</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {data.items.map((r: any) => (
                    <tr key={r.id} className="hover:bg-secondary/40">
                      <td className="py-2"><Link href={`/traces/${r.id}`} className="font-mono text-xs text-primary hover:underline">#{r.id}</Link></td>
                      <td className="py-2">
                        <Link href={`/traces/${r.id}`} className="hover:text-primary"><span className="font-mono text-xs text-muted-foreground">{r.task_key}</span> {r.task_name}</Link>
                        <div className="text-xs text-muted-foreground">{r.experiment}</div>
                      </td>
                      <td className="py-2 text-xs">{ARCH_NAMES[r.architecture] ?? r.architecture}<div className="text-muted-foreground">{r.model}</div></td>
                      <td className="py-2"><StatusPill status={r.status} />{r.failure_label && <div className="mt-0.5"><Pill tone="danger">{r.failure_label}</Pill></div>}</td>
                      <td className="tabular py-2">{r.steps}</td>
                      <td className="tabular py-2">{secs(r.latency_ms)}</td>
                      <td className="tabular py-2">{num(r.tokens)}</td>
                      <td className="tabular py-2">{costLabel(r.cost_usd, r.cost_basis, (v) => usd(v))}</td>
                      <td className="py-2 text-xs text-muted-foreground">{date(r.finished_at)}{r.data_source === "demo" && <div><SimulatedBadge /></div>}{r.source_system && <div><SourceBadge system={r.source_system} /></div>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="mt-3 flex items-center justify-between text-xs text-muted-foreground">
              <span>{num(data.total)} runs</span>
              <div className="flex items-center gap-2">
                <Button size="xs" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
                <span>Page {page} of {pages}</span>
                <Button size="xs" variant="outline" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button>
              </div>
            </div>
          </>
        )}
      </Panel>
    </div>
  );
}
