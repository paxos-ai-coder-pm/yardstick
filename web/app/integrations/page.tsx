"use client";

import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { CircleCheck, Download, FolderOpen, TriangleAlert } from "lucide-react";
import { useAppState } from "@/components/app-state";
import { Button } from "@/components/ui/button";
import { Field, inputCls, Loading, PageHeader, Panel, Pill, SourceBadge } from "@/components/ui-bits";
import { ApiError, post } from "@/lib/api";
import { date, num } from "@/lib/format";
import { useApi } from "@/lib/use-api";

const ABOUT: Record<string, string> = {
  lolo: "LoLo builds a baseline from a goal, then improves it one experiment at a time and keeps only changes that improve its metric. Each LoLo experiment becomes a run: kept changes count as successes, discarded ones as failures, with the metric, checks passing, timing, retries and tokens.",
  "9to5": "9to5 runs an eight-agent team in Claude Code. Each job becomes a run with a step per agent (lead, architect, two devs, testers and reviewer), its outcome, timing and tokens.",
};

export default function IntegrationsPage() {
  const { setSource } = useAppState();
  const { data, refresh } = useApi<any[]>("/api/imports");
  const [paths, setPaths] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);

  async function run(key: string) {
    setBusy(key);
    try {
      const r = await post<any>(`/api/imports/${key}`, paths[key] ? { path: paths[key] } : {});
      toast.success(`Imported ${r.runs} run${r.runs === 1 ? "" : "s"} from ${r.source}${r.skipped_lines ? ` (${r.skipped_lines} unreadable log lines skipped)` : ""}.`);
      refresh();
    } catch (e) {
      toast.error((e as ApiError).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div>
      <PageHeader title="Integrations" description="Bring runs from LoLo and 9to5 into Yardstick, so their performance, reliability and effort show up in the same dashboards. The importers only read; they never change either project." />
      {!data ? <Loading /> : (
        <div className="grid gap-4 lg:grid-cols-2">
          {data.map((s) => (
            <Panel key={s.key} title={s.name} actions={<SourceBadge system={s.key} />}>
              <p className="text-sm text-muted-foreground">{ABOUT[s.key]}</p>
              <div className="mt-4 space-y-3">
                <Field label="Folder" hint={s.found ? "Found." : "Not found here. Enter the folder that holds the project."}>
                  <div className="flex gap-2">
                    <input className={inputCls + " font-mono text-xs"} value={paths[s.key] ?? s.path} onChange={(e) => setPaths({ ...paths, [s.key]: e.target.value })} aria-label={`${s.name} folder`} />
                  </div>
                </Field>
                <div className="flex items-start gap-2 text-xs">
                  <span className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap">
                    {s.found ? <><CircleCheck className="size-3.5 text-success" /> Data found</> : <><TriangleAlert className="size-3.5 text-warning" /> No data found at this path</>}
                  </span>
                  <span className="text-muted-foreground">· reads {s.reads.join(", ")}</span>
                </div>
                <div className="grid grid-cols-3 gap-3 rounded-lg border p-3 text-sm">
                  <div><div className="text-xs text-muted-foreground">Imported runs</div><div className="tabular font-medium">{num(s.runs)}</div></div>
                  <div><div className="text-xs text-muted-foreground">Succeeded</div><div className="tabular font-medium">{num(s.succeeded)}</div></div>
                  <div><div className="text-xs text-muted-foreground">Cost</div><div className="font-medium">Subscription</div><div className="text-xs text-muted-foreground">not metered</div></div>
                </div>
                {s.last_import && (
                  <p className="text-xs text-muted-foreground">Last import {date(s.last_import.at)} {new Date(s.last_import.at).toLocaleTimeString()}: {s.last_import.runs} runs{s.last_import.skipped_lines ? `, ${s.last_import.skipped_lines} unreadable lines skipped` : ""}.{s.last_import.warnings?.length ? ` ${s.last_import.warnings.join(" ")}` : ""}</p>
                )}
                <div className="flex flex-wrap items-center gap-2">
                  <Button size="sm" onClick={() => run(s.key)} disabled={busy !== null}><Download /> {busy === s.key ? "Importing…" : s.runs ? "Import again" : "Import"}</Button>
                  {s.experiments.map((e: any) => (
                    <Link key={e.id} href={`/experiments/${e.id}`} onClick={() => setSource("imported")} className="inline-flex h-7 items-center gap-1 rounded-md border px-2 text-xs hover:bg-secondary"><FolderOpen className="size-3.5" /> {e.name}</Link>
                  ))}
                </div>
              </div>
            </Panel>
          ))}
          <Panel title="How imported data is handled" className="lg:col-span-2">
            <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
              <li>Read-only: files are opened for reading only. Nothing in either folder is written, moved or locked.</li>
              <li>Labeled and kept apart: imported runs appear under the <b className="text-foreground">Imported</b> data source with a LoLo or 9to5 badge, never mixed with live experiments or demo data.</li>
              <li>Cost: both tools run on a Claude subscription, so runs show <Pill>Subscription</Pill> and never $0. The list-price figure Claude Code prints is shown for information and never counted as spend.</li>
              <li>Importing again updates the same runs instead of adding duplicates.</li>
              <li>Starting LoLo or 9to5 runs from Yardstick is future work.</li>
            </ul>
          </Panel>
        </div>
      )}
    </div>
  );
}
