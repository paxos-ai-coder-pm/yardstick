"use client";

import Link from "next/link";
import { useAppState } from "@/components/app-state";
import { Empty, Loading, PageHeader, Panel, Pill, SimulatedBadge } from "@/components/ui-bits";
import { date, label, pct } from "@/lib/format";
import { useApi } from "@/lib/use-api";

const CONF: Record<string, { t: "success" | "info" | "warning"; l: string }> = {
  deterministic: { t: "success", l: "deterministic" },
  judge_independent: { t: "info", l: "independent judge" },
  judge_low_confidence: { t: "warning", l: "local judge, low confidence" },
  self_judged: { t: "warning", l: "self-judged" },
  grading_failed: { t: "warning", l: "grading failed" },
};

export default function EvaluationsPage() {
  const { source } = useAppState();
  const { data } = useApi<any>(`/api/evaluations?source=${source}`);
  return (
    <div>
      <PageHeader title="Evaluations" description="How each run was graded. Deterministic checks come first; an LLM judge is only used where nothing else works." showSource />
      {!data ? <Loading /> : data.items.length === 0 ? (
        <Empty title="No graded runs yet">Grades appear here as experiment runs finish.</Empty>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {data.summary.map((s: any) => (
              <div key={s.method} className="rounded-xl border bg-card p-4">
                <div className="text-xs text-muted-foreground">{label(s.method)}</div>
                <div className="tabular mt-1 font-mono text-xl font-medium">{pct(s.pass_rate)}</div>
                <div className="text-xs text-muted-foreground">pass rate over {s.runs} runs · mean score {s.mean_score.toFixed(2)}</div>
              </div>
            ))}
          </div>
          <Panel title="Recent grades" actions={source === "demo" ? <SimulatedBadge /> : undefined}>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-sm">
                <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-2 font-normal">Task</th><th className="pb-2 font-normal">Configuration</th><th className="pb-2 font-normal">Method</th><th className="pb-2 font-normal">Score</th><th className="pb-2 font-normal">Result</th><th className="pb-2 font-normal">Confidence</th><th className="pb-2 font-normal">When</th></tr></thead>
                <tbody className="divide-y">
                  {data.items.slice(0, 100).map((i: any) => (
                    <tr key={i.run_id}>
                      <td className="py-2"><Link href={`/experiments/${i.experiment_id}`} className="hover:text-primary"><span className="font-mono text-xs text-muted-foreground">{i.task_key}</span> {i.task_name}</Link></td>
                      <td className="py-2 text-xs">{i.arm}</td>
                      <td className="py-2 text-xs">{label(i.method)}{i.evaluator_model && <div className="text-muted-foreground">{i.evaluator_model}</div>}</td>
                      <td className="tabular py-2">{i.score == null ? "—" : i.score.toFixed(2)}</td>
                      <td className="py-2">{i.passed ? <Pill tone="success">pass</Pill> : <Pill tone="danger">fail</Pill>}</td>
                      <td className={"py-2 text-xs " + (CONF[i.confidence]?.t === "warning" ? "text-warning" : "text-muted-foreground")}>{CONF[i.confidence]?.l ?? i.confidence}</td>
                      <td className="py-2 text-xs text-muted-foreground">{date(i.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
        </div>
      )}
    </div>
  );
}
