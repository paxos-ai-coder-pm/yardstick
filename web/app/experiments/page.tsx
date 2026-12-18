"use client";

import Link from "next/link";
import { useState } from "react";
import { Plus } from "lucide-react";
import { useAppState } from "@/components/app-state";
import { Empty, ErrorNote, Loading, PageHeader, Panel, SimulatedBadge, SourceBadge, StatusPill } from "@/components/ui-bits";
import type { Experiment } from "@/lib/api";
import { ARCH_NAMES, date, num } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

export default function ExperimentsPage() {
  const { source } = useAppState();
  const [archived, setArchived] = useState(false);
  const { data, error, loading } = useApi<Experiment[]>(`/api/experiments?source=${source}&archived=${archived}`, 5000);
  return (
    <div>
      <PageHeader
        title="Experiments"
        description="Controlled comparisons between models and agent architectures."
        showSource
        actions={<Link href="/experiments/new" className="inline-flex h-8 items-center gap-1 rounded-lg bg-primary px-3 text-sm font-medium text-primary-foreground hover:bg-primary/90"><Plus className="size-4" /> New experiment</Link>}
      />
      <div className="mb-3 inline-flex rounded-lg border bg-card p-0.5 text-xs">
        {[false, true].map((a) => (
          <button key={String(a)} onClick={() => setArchived(a)} className={cn("rounded-md px-2.5 py-1", archived === a ? "bg-secondary" : "text-muted-foreground")}>{a ? "Archived" : "Active"}</button>
        ))}
      </div>
      <ErrorNote error={error} />
      {loading && !data ? <Loading /> : data && data.length === 0 ? (
        <Empty title={source === "live" ? "No live experiments yet" : "No experiments"} action={<Link href="/experiments/new" className="text-sm text-primary hover:underline">Build one</Link>}>
          {source === "live" ? "Your first experiment can run on LM Studio for free." : undefined}
        </Empty>
      ) : (
        <Panel>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-sm">
              <thead className="text-left text-xs text-muted-foreground">
                <tr><th className="pb-2 font-normal">Experiment</th><th className="pb-2 pr-6 font-normal">Configurations</th><th className="pb-2 pr-6 text-right font-normal">Runs</th><th className="pb-2 pr-6 font-normal">Created</th><th className="pb-2 font-normal">Status</th></tr>
              </thead>
              <tbody className="divide-y">
                {data?.map((e) => (
                  <tr key={e.id} className="hover:bg-secondary/40">
                    <td className="py-2.5 pr-3">
                      <Link href={`/experiments/${e.id}`} className="font-medium hover:text-primary">{e.name}</Link>
                      {e.data_source === "demo" && <SimulatedBadge className="ml-2" />}<SourceBadge system={e.source_system} className="ml-2" />
                      {e.hypothesis && <div className="max-w-lg truncate text-xs text-muted-foreground">{e.hypothesis}</div>}
                    </td>
                    <td className="py-2.5 pr-6 text-xs text-muted-foreground">{e.arms.map((a) => `${ARCH_NAMES[a.architecture] ?? a.architecture} · ${a.model_id}`).join(", ")}</td>
                    <td className="tabular py-2.5 pr-6 text-right font-mono">{num(e.total_runs ?? 0)}</td>
                    <td className="py-2.5 pr-6 text-xs whitespace-nowrap text-muted-foreground">{date(e.created_at)}</td>
                    <td className="py-2.5"><StatusPill status={e.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
    </div>
  );
}
