"use client";

import { useEffect, useState } from "react";
import { Copy, Plus } from "lucide-react";
import { AgentGraph } from "@/components/agent-graph";
import { Button } from "@/components/ui/button";
import { Loading, PageHeader, Panel, Pill } from "@/components/ui-bits";
import { WorkflowEditor } from "@/components/workflow-editor";
import { label, usd } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const BLANK = {
  roles: [
    { name: "executor", title: "Executor", system: "You solve the task. Be concise: no more than 150 words unless the task needs code.", depends_on: [] },
    { name: "reviewer", title: "Reviewer", system: "You check the executor's answer, fix any mistakes and write the final answer. End your reply with a line that starts with 'FINAL ANSWER:' followed by the answer in exactly the format the task asks for.", depends_on: ["executor"] },
  ],
  final_role: "reviewer",
};

export default function AgentStudioPage() {
  const { data, refresh } = useApi<any[]>("/api/agent-configs");
  const [sel, setSel] = useState<number | null>(null);
  const [role, setRole] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ spec: any; name: string } | null>(null);
  useEffect(() => {
    if (data?.length && sel === null) setSel(data.find((c) => c.architecture === "eight")?.id ?? data[0].id);
  }, [data, sel]);
  const cfg = data?.find((c) => c.id === sel);
  const r = cfg?.spec.roles.find((x: any) => x.name === role);

  return (
    <div>
      <PageHeader
        title="Agent Studio"
        description="The agent architectures experiments can use. Build your own workflow by dragging agents onto a canvas and connecting them; every save is a new version, so past experiments keep the version they ran."
        actions={!editing && <Button size="sm" onClick={() => setEditing({ spec: BLANK, name: "My workflow" })}><Plus /> New workflow</Button>}
      />
      {!data ? <Loading /> : editing ? (
        <WorkflowEditor
          initial={editing.spec}
          initialName={editing.name}
          onCancel={() => setEditing(null)}
          onSaved={(c) => { setEditing(null); refresh(); setSel(c.id); setRole(null); }}
        />
      ) : (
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
          </Panel>
          {cfg && (
            <div className="space-y-4">
              <Panel
                title={`${cfg.name}${cfg.builtin ? "" : ` v${cfg.version}`}`}
                subtitle={`${cfg.agents} agents in ${cfg.spec.stages.length} stages. Agents in the same column run in parallel. Click an agent to see its instructions.`}
                actions={<Button size="sm" variant="outline" onClick={() => setEditing({ spec: cfg.spec, name: cfg.builtin ? `${cfg.name} (custom)` : cfg.name })}><Copy /> {cfg.builtin ? "Customize a copy" : "Edit as new version"}</Button>}
              >
                <AgentGraph spec={cfg.spec} onSelect={setRole} selected={role} height={360} />
              </Panel>
              <Panel title={r ? r.title : "Stages"}>
                {r ? (
                  <div className="space-y-2 text-sm">
                    <div className="flex flex-wrap gap-1.5">
                      <Pill>{r.depends_on.length ? `Reads: ${r.depends_on.map(label).join(", ")}` : "Reads: the task only"}</Pill>
                      {cfg.spec.final_role === r.name && <Pill tone="primary">writes the graded answer</Pill>}
                      {r.model && <Pill>model: {r.model}</Pill>}
                      {r.max_retries != null && <Pill>{r.max_retries} retries</Pill>}
                      {r.budget_usd != null && <Pill>budget {usd(r.budget_usd)}</Pill>}
                      {r.max_tokens != null && <Pill>{r.max_tokens} max tokens</Pill>}
                      {r.condition && r.condition.type !== "always" && <Pill tone="warning">runs only if {label(r.condition.role)}&apos;s output {r.condition.type === "if_contains" ? "contains" : "doesn't contain"} &quot;{r.condition.text}&quot;</Pill>}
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
