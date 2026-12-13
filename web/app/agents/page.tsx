"use client";

import { useEffect, useState } from "react";
import { AgentGraph } from "@/components/agent-graph";
import { Loading, PageHeader, Panel, Pill } from "@/components/ui-bits";
import { label } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

export default function AgentStudioPage() {
  const { data } = useApi<any[]>("/api/agent-configs");
  const [sel, setSel] = useState<number | null>(null);
  const [role, setRole] = useState<string | null>(null);
  useEffect(() => {
    if (data?.length && sel === null) setSel(data.find((c) => c.architecture === "eight")?.id ?? data[0].id);
  }, [data, sel]);
  const cfg = data?.find((c) => c.id === sel);
  const r = cfg?.spec.roles.find((x: any) => x.name === role);

  return (
    <div>
      <PageHeader title="Agent Studio" description="The agent architectures experiments can use. The eight-agent roster copies 9to5's team." />
      {!data ? <Loading /> : (
        <div className="grid gap-4 lg:grid-cols-[240px_minmax(0,1fr)]">
          <Panel title="Architectures">
            <ul className="space-y-1">
              {data.map((c) => (
                <li key={c.id}>
                  <button onClick={() => { setSel(c.id); setRole(null); }} className={cn("flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left text-sm", sel === c.id ? "bg-secondary" : "hover:bg-secondary/50")}>
                    <span className="truncate">{c.name}{!c.builtin && ` v${c.version}`}</span><span className="text-xs text-muted-foreground">{c.agents}</span>
                  </button>
                </li>
              ))}
            </ul>
            <p className="mt-4 rounded-md bg-secondary/60 p-2 text-xs text-muted-foreground">
              A drag-and-drop editor for custom workflows, with per-agent models, budgets and retry limits, arrives in Phase 2. The API already accepts custom architectures.
            </p>
          </Panel>
          {cfg && (
            <div className="space-y-4">
              <Panel title={cfg.name} subtitle={`${cfg.agents} agents in ${cfg.spec.stages.length} stages. Agents in the same column run in parallel. Click an agent to see its instructions.`}>
                <AgentGraph spec={cfg.spec} onSelect={setRole} selected={role} height={360} />
              </Panel>
              <Panel title={r ? r.title : "Stages"}>
                {r ? (
                  <div className="space-y-2 text-sm">
                    <div className="flex flex-wrap gap-1.5">
                      <Pill>{r.depends_on.length ? `Reads: ${r.depends_on.map(label).join(", ")}` : "Reads: the task only"}</Pill>
                      {cfg.spec.final_role === r.name && <Pill tone="primary">writes the graded answer</Pill>}
                    </div>
                    <pre className="whitespace-pre-wrap rounded-md bg-background/60 p-3 font-mono text-[12px]">{r.system}</pre>
                  </div>
                ) : (
                  <ol className="space-y-1.5 text-sm">
                    {cfg.spec.stages.map((s: string[], i: number) => (
                      <li key={i}><span className="mr-2 text-xs text-muted-foreground">Stage {i + 1}</span>{s.map((n) => cfg.spec.roles.find((x: any) => x.name === n)?.title ?? n).join(" + ")}</li>
                    ))}
                  </ol>
                )}
              </Panel>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
