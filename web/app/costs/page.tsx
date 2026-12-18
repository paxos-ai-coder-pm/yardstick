"use client";

import Link from "next/link";
import { useAppState } from "@/components/app-state";
import { Empty, ErrorNote, Loading, PageHeader, Panel, Pill, SimulatedBadge, Stat } from "@/components/ui-bits";
import { date, num, usd } from "@/lib/format";
import { useApi } from "@/lib/use-api";

export default function CostsPage() {
  const { source } = useAppState();
  const { data, error } = useApi<any>(`/api/costs?source=${source}`);
  return (
    <div>
      <PageHeader title="Cost analytics" description="Where the money goes, per model and per experiment." showSource />
      {error && !data ? <ErrorNote error={error} /> : !data ? <Loading /> : (
        <div className="space-y-4">
          {source === "demo" && <div className="flex items-center gap-2 text-sm text-muted-foreground"><SimulatedBadge /> Demo costs use invented prices.</div>}
          <div className="grid grid-cols-2 gap-4 rounded-xl border bg-card p-4 sm:grid-cols-4">
            <Stat label="Real spend this month" value={usd(data.budget.month_spend_usd, 2)} sub="From the budget ledger" />
            <Stat label="Monthly cap" value={usd(data.budget.monthly_cap_usd, 2)} />
            <Stat label="Per-experiment cap" value={usd(data.budget.experiment_cap_usd, 2)} />
            <Stat label="Confirmation above" value={usd(data.budget.confirm_threshold_usd, 2)} />
          </div>
          <p className="text-xs text-muted-foreground">{data.note}</p>
          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="By model">
              {data.by_model.length === 0 ? <Empty title="No runs yet" /> : (
                <table className="w-full text-sm">
                  <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-2 font-normal">Model</th><th className="pb-2 font-normal">Spend</th><th className="pb-2 font-normal">Runs</th><th className="pb-2 font-normal">Cost / success</th><th className="pb-2 font-normal">Tokens</th></tr></thead>
                  <tbody className="divide-y">
                    {data.by_model.map((m: any) => (
                      <tr key={`${m.provider}/${m.model}`}>
                        <td className="py-2">{m.model} <span className="text-xs text-muted-foreground">{m.provider}</span>{m.unpriced > 0 && <Pill tone="warning">{m.unpriced} without a known cost</Pill>}</td>
                        <td className="tabular py-2">{usd(m.cost)}{!m.cost_complete && <span className="text-xs text-muted-foreground"> + unknown</span>}</td><td className="tabular py-2">{num(m.runs)}</td>
                        <td className="tabular py-2">{usd(m.cost_per_success)}</td><td className="tabular py-2">{num(m.tokens)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>
            <Panel title="By experiment">
              {data.by_experiment.length === 0 ? <Empty title="No runs yet" /> : (
                <table className="w-full text-sm">
                  <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-2 font-normal">Experiment</th><th className="pb-2 font-normal">Spend</th><th className="pb-2 font-normal">Runs</th><th className="pb-2 font-normal">Cost / success</th></tr></thead>
                  <tbody className="divide-y">
                    {data.by_experiment.map((e: any) => (
                      <tr key={e.experiment_id}>
                        <td className="max-w-[260px] truncate py-2"><Link href={`/experiments/${e.experiment_id}`} className="hover:text-primary">{e.experiment}</Link></td>
                        <td className="tabular py-2">{usd(e.cost)}{!e.cost_complete && <span className="text-xs text-muted-foreground"> + unknown</span>}</td><td className="tabular py-2">{num(e.runs)}</td><td className="tabular py-2">{usd(e.cost_per_success)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>
          </div>
          {source === "live" && (
            <Panel title="Budget ledger" subtitle="Every paid call, written as it completes. Local runs don't appear because they have no API fee.">
              {data.ledger.length === 0 ? <p className="text-sm text-muted-foreground">No paid calls yet.</p> : (
                <table className="w-full text-sm">
                  <thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-2 font-normal">When</th><th className="pb-2 font-normal">Source</th><th className="pb-2 font-normal">Experiment</th><th className="pb-2 font-normal">Amount</th></tr></thead>
                  <tbody className="divide-y">
                    {data.ledger.map((l: any) => (
                      <tr key={l.id}><td className="py-1.5 text-xs">{date(l.created_at)}</td><td className="py-1.5">{l.source}</td><td className="py-1.5">{l.experiment_id ?? "—"}</td><td className="tabular py-1.5">{usd(l.amount_usd)}</td></tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>
          )}
        </div>
      )}
    </div>
  );
}
