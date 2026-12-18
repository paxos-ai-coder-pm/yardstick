"use client";

import Link from "next/link";
import { FileText } from "lucide-react";
import { useAppState } from "@/components/app-state";
import { ReportSections } from "@/components/report-view";
import { Empty, ErrorNote, Loading, NativeSelect, PageHeader, Panel, SimulatedBadge } from "@/components/ui-bits";
import { useApi, useSourceState } from "@/lib/use-api";

export default function SummaryPage() {
  const { source } = useAppState();
  const exps = useApi<any[]>(`/api/finance/experiments?source=${source}`).data;
  // The selected experiment belongs to the source it was picked under; switching source clears it.
  const [expId, setExpId] = useSourceState(source, "");
  const { data, error } = useApi<any>(`/api/summary?source=${source}${expId ? `&experiment_id=${expId}` : ""}`);
  return (
    <div>
      <PageHeader
        title="Executive summary"
        description="The headline result of an experiment for leadership: what was compared, what it showed, what it would save and how sure we are."
        showSource
        actions={<Link href="/reports" className="inline-flex h-7 items-center gap-1 rounded-md border px-2.5 text-[0.8rem] hover:bg-secondary"><FileText className="size-3.5" /> Full report</Link>}
      />
      {exps && exps.length > 0 && (
        <div className="mb-4 flex items-center gap-2">
          <NativeSelect aria-label="Experiment" className="w-80" value={expId} onChange={(e) => setExpId(e.target.value)}>
            <option value="">Most recent experiment</option>
            {exps.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
          </NativeSelect>
          {source === "demo" && <SimulatedBadge />}
        </div>
      )}
      <ErrorNote error={error} />
      {!data ? <Loading /> : data.empty ? (
        <Empty title="Nothing to summarize yet">Run an experiment{source === "live" ? ", or switch to demo data" : ""}.</Empty>
      ) : (
        <Panel>
          <div className="max-w-4xl">
            <h2 className="text-xl font-medium">{data.experiment.name}</h2>
            <p className="mb-5 text-xs text-muted-foreground">Built from stored results with fixed rules. No figure here is written by a model.</p>
            <ReportSections sections={data.sections} />
          </div>
        </Panel>
      )}
    </div>
  );
}
