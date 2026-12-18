"use client";

import Link from "next/link";
import { Empty, Loading, PageHeader, Panel, StatusPill } from "@/components/ui-bits";
import type { Experiment } from "@/lib/api";
import { date } from "@/lib/format";
import { useApi } from "@/lib/use-api";

export default function LivePage() {
  const { data } = useApi<Experiment[]>("/api/experiments?source=live", 3000);
  const active = (data ?? []).filter((e) => ["running", "queued", "paused"].includes(e.status));
  const recent = (data ?? []).filter((e) => !["running", "queued", "paused", "draft"].includes(e.status)).slice(0, 8);
  return (
    <div>
      <PageHeader title="Live executions" description="Experiments running now. Open one to watch its agents work in real time." />
      {!data ? <Loading /> : (
        <div className="space-y-4">
          <Panel title={`Running now (${active.length})`}>
            {active.length === 0 ? (
              <Empty title="Nothing is running" action={<Link href="/experiments/new" className="text-sm text-primary hover:underline">Start an experiment</Link>} />
            ) : (
              <ul className="grid gap-3 md:grid-cols-2">
                {active.map((e) => {
                  const done = Object.entries(e.run_counts ?? {}).filter(([s]) => !["pending", "running"].includes(s)).reduce((a, [, n]) => a + n, 0);
                  return (
                    <li key={e.id}>
                      <Link href={`/experiments/${e.id}`} className="block rounded-lg border bg-elevated/30 p-3 hover:bg-elevated">
                        <div className="flex items-center justify-between gap-2"><span className="truncate font-medium">{e.name}</span><StatusPill status={e.status} /></div>
                        <div className="mt-3 h-1.5 overflow-hidden rounded bg-secondary"><div className="h-full origin-left bg-primary transition-transform duration-300 ease-[var(--ease)]" style={{ transform: `scaleX(${e.total_runs ? done / e.total_runs : 0})` }} /></div>
                        <div className="tabular mt-1 text-xs text-muted-foreground">{done} of {e.total_runs} runs · {e.arms.length} configurations</div>
                      </Link>
                    </li>
                  );
                })}
              </ul>
            )}
          </Panel>
          <Panel title="Recently finished">
            {recent.length === 0 ? <p className="text-sm text-muted-foreground">No finished live experiments yet.</p> : (
              <ul className="divide-y">
                {recent.map((e) => (
                  <li key={e.id} className="flex items-center justify-between py-2 text-sm">
                    <Link href={`/experiments/${e.id}`} className="hover:text-primary">{e.name}</Link>
                    <span className="flex items-center gap-2 text-xs text-muted-foreground">{date(e.finished_at ?? e.created_at)} <StatusPill status={e.status} /></span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      )}
    </div>
  );
}
